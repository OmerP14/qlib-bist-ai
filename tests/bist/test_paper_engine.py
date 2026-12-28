"""Paper trading: accounting, timing, risk and frozen versions, on invented prices."""

import json
import sqlite3
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pytest

from qlib_bist.backtesting import simulate
from qlib_bist.data.schemas import SCHEMAS
from qlib_bist.data.synthetic import SOURCE, synthetic_market
from qlib_bist.models.governance import ModelRegistry, Status
from qlib_bist.models.panel import compact_panel
from qlib_bist.paper_trading import engine, strategies
from qlib_bist.paper_trading.database import Database
from qlib_bist.paper_trading.engine import (
    ALL,
    active_portfolios,
    create_portfolio,
    halt_all,
    market_clock,
    release_halt,
    run_cycle,
    set_up,
)
from qlib_bist.paper_trading.execution import fill_order
from qlib_bist.paper_trading.market import build_context, confirmation, until
from qlib_bist.paper_trading.reports import outlook, prospective
from qlib_bist.paper_trading.settings import load_settings
from qlib_bist.paper_trading.strategies import BY_NAME, IntegrityError

CLOCK = market_clock("BIST")
DAYS = [s.day for s in CLOCK.sessions if date(2026, 3, 2) <= s.day <= date(2026, 6, 30)]


@pytest.fixture(scope="module")
def data():
    return synthetic_market(24, start=date(2024, 6, 3))


class Bot:
    """Replays sessions the way the program meets them."""

    def __init__(self, folder, data, **settings):
        self.data, self.folder = data, folder
        self.db = Database(folder / "paper.db")
        self.registry = ModelRegistry(folder / "registry.jsonl")
        self.sectors = {f"SYN{n:03d}": f"sector {n % 6}" for n in range(24)}
        base = load_settings(folder)["BIST"]
        self.settings = replace(base, **settings)

    def moment(self, day, minutes=5):
        return CLOCK.ready_at(day) + timedelta(minutes=minutes)

    def context(self, day, minutes=5):
        rows = self.db.rows("SELECT name FROM control WHERE name LIKE 'onay:%'")
        confirmed = frozenset(row["name"] for row in rows)
        moment = self.moment(day, minutes)
        return build_context(CLOCK, "test", self.data, moment, sectors=self.sectors, confirmed=confirmed)

    def open(self, day, name="al_ve_tut"):
        return create_portfolio(
            self.db,
            BY_NAME[name],
            self.settings,
            self.context(day),
            self.moment(day),
            models=self.folder,
            registry=self.registry,
        )

    def cycle(self, day, minutes=5):
        return run_cycle(
            self.db, self.context(day, minutes), self.moment(day, minutes), models=self.folder, registry=self.registry
        )

    def count(self, table, where="1"):
        return self.db.one(f"SELECT count(*) AS n FROM {table} WHERE {where}")["n"]


@pytest.fixture
def bot(tmp_path, data):
    bot = Bot(tmp_path, data)
    yield bot
    bot.db.close()


def with_prices(data, change):
    table = data.daily_prices.to_pandas()
    change(table)
    return replace(data, daily_prices=pa.Table.from_pandas(table, SCHEMAS["daily_prices"], preserve_index=False))


def scaled(data, instrument, first, factor):
    """Multiply every price of an instrument from a date on."""

    def change(table):
        rows = (table["instrument_id"] == instrument) & (table["date"] >= first)
        for name in ("open", "high", "low", "close"):
            table.loc[rows, name] = table.loc[rows, name] * factor

    return with_prices(data, change)


def with_action(data, instrument, day, kind, **terms):
    row = dict.fromkeys(SCHEMAS["corporate_actions"].names)
    row.update(
        action_id=f"{instrument}-{day}-{kind}",
        instrument_id=instrument,
        action_type=kind,
        announced_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ex_date=day,
        provenance_id=SOURCE,
        **terms,
    )
    actions = pa.Table.from_pylist([row], schema=SCHEMAS["corporate_actions"])
    return replace(data, corporate_actions=pa.concat_tables([data.corporate_actions, actions]))


def test_orders_are_filled_at_the_next_open_with_costs(bot):
    bot.open(DAYS[0])
    assert bot.cycle(DAYS[0]).orders == 25 - 1  # every share of the small market
    assert bot.count("executions") == 0 and bot.count("positions") == 0
    assert bot.db.one("SELECT value FROM valuations")["value"] == 100_000
    bot.cycle(DAYS[1])
    history = bot.context(DAYS[1]).history
    trades = bot.db.rows("SELECT e.*, o.instrument FROM executions e JOIN orders o ON o.id = e.order_id")
    assert trades
    for trade in trades:
        opening = history.open.at[DAYS[1], trade["instrument"]]
        assert trade["session"] == str(DAYS[1])
        assert opening * 1.0005 - 1e-6 <= trade["price"] <= opening * 1.0005 + 1.0
        assert trade["commission"] == pytest.approx(trade["shares"] * trade["price"] * 0.00205)
    assert bot.db.check() == []


def test_account_agrees_with_the_reference_simulator(tmp_path, data):
    wide = replace(
        load_settings(tmp_path)["BIST"].risk,
        min_cash=0.0,
        max_sector=1.0,
        max_order=1.0,
        max_daily_turnover=1.0,
        max_correlation=1.0,
        max_volatility=9.0,
    )
    bot = Bot(tmp_path, data, risk=wide)
    bot.open(DAYS[0])
    for day in DAYS[:30]:
        bot.cycle(day)
    values = [row["value"] for row in bot.db.rows("SELECT value FROM valuations ORDER BY session")]
    context = bot.context(DAYS[29])
    weights = pd.DataFrame([{code: 0.95 / 24 for code in sorted(context.shares)}], index=[DAYS[0]])
    expected = simulate(context.history, weights, bot.settings.costs, DAYS[1], DAYS[29])
    assert values == pytest.approx(expected.account.tolist(), rel=1e-9)
    bot.db.close()


def test_later_prices_change_nothing(tmp_path, data):
    """Decisions of a day must be the same if everything after it is different."""
    results = []
    for number, prices in enumerate((data, scaled(data, "SYN003", DAYS[1], 1.15))):
        folder = tmp_path / str(number)
        folder.mkdir()
        bot = Bot(folder, prices)
        for name in ("al_ve_tut", "momentum", "hareketli_ortalama"):
            bot.open(DAYS[0], name)
        bot.cycle(DAYS[0])
        results.append(bot.db.rows("SELECT portfolio_id, instrument, requested, approved, explanation FROM orders"))
        bot.db.close()
    assert results[0] and results[0] == results[1]


def test_data_after_the_moment_are_cut_off(bot):
    context = bot.context(DAYS[5], minutes=-60)  # before the prices of the day can be expected
    assert context.last_session == DAYS[4]
    assert max(context.data.daily_prices["date"].to_pylist()) == DAYS[4]
    with pytest.raises(ValueError, match="US verisi kullanılamaz"):
        names = ("instruments", "market_segments", "price_limits")
        us = replace(bot.data, market=market_clock("US").market, **{n: SCHEMAS[n].empty_table() for n in names})
        build_context(CLOCK, "test", us, bot.moment(DAYS[5]), sectors={})


def test_a_repeated_run_does_nothing(bot):
    bot.open(DAYS[0])
    bot.cycle(DAYS[0])
    bot.cycle(DAYS[1])
    before = {t: bot.count(t) for t in ("orders", "executions", "transactions", "valuations", "signals")}
    for minutes in (6, 30):
        assert bot.cycle(DAYS[1], minutes).processed == 0
    assert before == {table: bot.count(table) for table in before}


@pytest.mark.parametrize("step", ["settle", "corporate_actions", "fill", "value", "decide", "_record"])
def test_an_interrupted_session_leaves_no_trace(bot, monkeypatch, step):
    bot.open(DAYS[0])
    bot.cycle(DAYS[0])
    dump = list(bot.db._connection.iterdump())
    original = getattr(engine._Portfolio, step)

    def crash(self, *arguments):
        original(self, *arguments)
        raise KeyboardInterrupt

    monkeypatch.setattr(engine._Portfolio, step, crash)
    with pytest.raises(KeyboardInterrupt):
        bot.cycle(DAYS[1])
    assert list(bot.db._connection.iterdump()) == dump
    monkeypatch.undo()
    assert bot.cycle(DAYS[1]).processed == 1 and bot.count("executions") > 0


def test_missed_sessions_are_valued_but_not_traded(bot):
    bot.open(DAYS[0])
    bot.cycle(DAYS[0])
    result = bot.cycle(DAYS[4])  # the computer was off for three evenings
    assert result.processed == 4
    fills = bot.db.rows("SELECT DISTINCT session FROM executions")
    assert [row["session"] for row in fills] == [str(DAYS[1])]  # only what was ordered in time
    decided = [row["decision_session"] for row in bot.db.rows("SELECT DISTINCT decision_session FROM orders")]
    assert decided == [str(DAYS[0]), str(DAYS[4])]
    assert bot.count("decisions") == 2  # the rest of the old decision was calculated again
    assert bot.count("audit", "action = 'eski hedefler silindi'") == 1


def test_no_order_after_the_next_open(bot):
    bot.open(DAYS[0])
    opens = CLOCK.session(DAYS[1]).opens
    late = int((opens - CLOCK.ready_at(DAYS[0])).total_seconds() // 60)
    assert bot.cycle(DAYS[0], late).orders == 0 and bot.count("orders") == 0
    assert bot.count("valuations") == 1


def test_proceeds_arrive_after_two_sessions(tmp_path, data):
    bot = Bot(tmp_path, data)
    bot.open(DAYS[0], "esit_agirlik")
    for day in DAYS[:24]:
        bot.cycle(day)
    sale = bot.db.one("SELECT * FROM transactions WHERE kind = 'SATIM' ORDER BY id")
    due = bot.db.one("SELECT * FROM pending_cash ORDER BY id")
    assert due["amount"] == sale["amount"] > 0
    assert due["due_session"] == str(CLOCK.after(date.fromisoformat(sale["session"]), 2))
    assert bot.db.one("SELECT min(settled_cash) AS m FROM valuations")["m"] >= 0
    assert bot.db.check() == []
    bot.db.close()


def test_split_and_dividend(tmp_path, data):
    day, code = DAYS[8], "SYN005"
    split = with_action(scaled(data, code, day, 0.5), code, day, "split", share_ratio=2.0)
    split = with_action(split, "SYN006", day, "cash_dividend", cash_per_share=1.0)
    bot = Bot(tmp_path, split)
    bot.open(DAYS[0])
    for current in DAYS[:8]:
        bot.cycle(current)
    held = {row["instrument"]: row for row in bot.db.rows("SELECT * FROM positions")}
    assert bot.cycle(day).waiting == []
    after = {row["instrument"]: row for row in bot.db.rows("SELECT * FROM positions")}
    assert after[code]["shares"] == 2 * held[code]["shares"]
    assert after[code]["average_cost"] == pytest.approx(held[code]["average_cost"] / 2)
    income = bot.db.one("SELECT * FROM transactions WHERE kind = 'NAKIT_HAK'")
    assert income["amount"] == held["SYN006"]["shares"]
    assert bot.db.check() == []
    bot.db.close()


def test_an_unexplained_jump_stops_the_portfolio_until_confirmed(tmp_path, data):
    day, code = DAYS[8], "SYN005"
    bot = Bot(tmp_path, scaled(data, code, day, 0.5))  # a split that nobody recorded
    bot.open(DAYS[0])
    for current in DAYS[:8]:
        bot.cycle(current)
    result = bot.cycle(day)
    assert result.processed == 0 and code in result.waiting[0]
    assert bot.count("halts") == 0  # an error in the data is not a loss
    bot.db.set_control(confirmation("BIST", day, code), "checked")
    assert bot.cycle(day).processed == 1
    bot.db.close()


def test_incomplete_prices_are_waited_for(tmp_path, data):
    day = DAYS[3]

    def change(table):
        rows = table.index[(table["date"] == day) & (table["instrument_id"] > "SYN010")]
        table.drop(rows, inplace=True)

    bot = Bot(tmp_path, with_prices(data, change))
    bot.open(DAYS[0])
    for current in DAYS[:3]:
        bot.cycle(current)
    result = bot.cycle(day)
    assert result.processed == 0 and "11 tanesinin" in result.waiting[0]
    bot.db.close()


def test_a_share_that_stops_trading_is_kept_at_its_last_price(tmp_path, data):
    code = "SYN007"

    def change(table):
        table.drop(table.index[(table["date"] >= DAYS[6]) & (table["instrument_id"] == code)], inplace=True)

    bot = Bot(tmp_path, with_prices(data, change))
    bot.open(DAYS[0])
    for current in DAYS[:10]:
        bot.cycle(current)
    assert bot.count("positions", f"instrument = '{code}'") == 1
    assert bot.count("transactions", "kind = 'SATIM'") == 0
    last = bot.db.one("SELECT * FROM valuations ORDER BY session DESC")
    assert last["session"] == str(DAYS[9]) and last["stale_positions"] == 1
    assert bot.count("risk_events", "code = 'unknown_value'") == 4
    bot.db.close()


def test_halt_survives_a_restart_and_needs_a_release(tmp_path, data):
    bot = Bot(tmp_path, data)
    bot.open(DAYS[0])
    bot.cycle(DAYS[0])
    assert halt_all(bot.db, "deneme", bot.moment(DAYS[0], 10)) > 0
    assert bot.count("orders", "status = 'BEKLIYOR'") == 0
    bot.db.close()
    bot = Bot(tmp_path, data)
    for current in DAYS[1:4]:
        assert bot.cycle(current).orders == 0
    assert bot.count("executions") == 0 and bot.count("valuations") == 4
    with pytest.raises(ValueError):
        release_halt(bot.db, ALL, " ", bot.moment(DAYS[3], 10))
    assert release_halt(bot.db, ALL, "incelendi", bot.moment(DAYS[3], 10))
    assert not release_halt(bot.db, ALL, "incelendi", bot.moment(DAYS[3], 11))
    bot.db.close()


def test_an_order_whose_session_opened_before_the_halt_is_still_filled(bot):
    bot.open(DAYS[0])
    bot.cycle(DAYS[0])
    evening = CLOCK.session(DAYS[1]).closes + timedelta(minutes=30)
    assert halt_all(bot.db, "akşam durduruldu", evening) == 0
    assert bot.cycle(DAYS[1]).orders == 0
    assert bot.count("executions") > 0


def test_drawdown_stops_only_its_own_portfolio_and_sells_nothing(tmp_path, data):
    crash = data
    for code in sorted(set(data.daily_prices["instrument_id"].to_pylist())):
        crash = scaled(scaled(crash, code, DAYS[6], 0.9), code, DAYS[7], 0.9)
    bot = Bot(tmp_path, crash)
    invested = bot.open(DAYS[0])
    for current in DAYS[:6]:
        bot.cycle(current)
    late = bot.open(DAYS[5], "momentum")
    assert not bot.cycle(DAYS[6]).waiting and not bot.cycle(DAYS[7]).waiting
    assert [row["scope"] for row in bot.db.rows("SELECT scope FROM halts")] == [str(invested)]
    assert bot.count("orders", f"portfolio_id = {invested} AND target_session > '{DAYS[7]}'") == 0
    assert bot.count("transactions", "kind = 'SATIM'") == 0
    assert bot.count("orders", f"portfolio_id = {late}") > 0
    bot.db.close()


def test_shares_without_a_sector_are_rejected_with_a_reason(bot):
    bot.sectors = {}
    bot.open(DAYS[0])
    bot.cycle(DAYS[0])
    orders = bot.db.rows("SELECT * FROM orders")
    assert orders and {row["outcome"] for row in orders} == {"REJECTED"}
    assert all("sektör" in row["explanation"] for row in orders)
    assert {row["direction"] for row in orders} == {"RISK_ARTIRAN"}


def test_fundamental_filter_rejects_what_is_unknown(bot):
    bot.settings = replace(bot.settings, fundamental_filter="pozitif_kar")
    bot.open(DAYS[0])
    bot.cycle(DAYS[0])
    assert bot.count("orders") == 0
    assert bot.count("data_events", "code = 'DISARIDA'") == 24


def test_fill_rules(data):
    context = build_context(CLOCK, "test", data, CLOCK.ready_at(DAYS[1]), sectors={})
    history, code, day = context.history, "SYN001", DAYS[1]
    costs = {"commission": 0.002, "slippage": 0.0005}

    def fill(shares, held=0.0, cash=1e6, table=history):
        return fill_order(table, day, code, shares, held=held, settled_cash=cash, costs=costs)

    previous, opening = history.close.at[DAYS[0], code], history.open.at[day, code]
    bought = fill(10)
    assert bought.shares == 10 and bought.cash == pytest.approx(-10 * bought.price * 1.002)
    assert fill(10, cash=3.5 * opening).shares == 3 and fill(10, cash=1.0).shares == 0
    assert fill(-10, held=4).shares == -4 and fill(-10).shares == 0
    for factor, blocked, possible in ((1.2, 5, -5), (0.8, -5, 5)):
        opens = history.open.copy()
        opens.loc[day, code] = previous * factor * (1.001 if factor > 1 else 0.999)
        table = replace(history, open=opens)
        assert fill(blocked, held=5, table=table).shares == 0
        assert fill(possible, held=5, table=table).shares == possible
    for name, value in (("open", np.nan), ("volume", 0.0)):
        changed = getattr(history, name).copy()
        changed.loc[day, code] = value
        assert "işlem görmedi" in fill(5, table=replace(history, **{name: changed})).note


def test_frozen_configuration(bot):
    first = bot.open(DAYS[0])
    bot.cycle(DAYS[0])
    bot.settings = replace(bot.settings, risk=replace(bot.settings.risk, max_position=0.05))
    bot.cycle(DAYS[1])  # a changed setting does not touch the running version
    old = json.loads(active_portfolios(bot.db)[0]["config"])
    assert old["risk"]["max_position"] == 0.10
    second = bot.open(DAYS[1])
    (current,) = active_portfolios(bot.db)
    assert (current["id"], current["version"], current["settled_cash"]) == (second, 2, 100_000)
    assert current["evaluation_start"] == str(DAYS[2]) and current["first_session"] == str(DAYS[1])
    assert json.loads(current["config"])["risk"]["max_position"] == 0.05
    assert bot.count("valuations", f"portfolio_id = {first}") == 2  # the old record remains
    bot.db.run("UPDATE strategy_versions SET config = replace(config, '0.05', '0.5') WHERE retired_at IS NULL")
    assert "ayarları değişmiş" in bot.cycle(DAYS[1]).waiting[0]
    assert bot.count("halts") == 1


def test_changed_rules_need_a_new_version(bot, monkeypatch):
    bot.open(DAYS[0])
    monkeypatch.setattr(engine, "RULES_VERSION", 2)
    assert "yeni bir sürüm" in bot.cycle(DAYS[0]).waiting[0] and bot.count("valuations") == 0


def test_unvalidated_models_cannot_run_a_validated_portfolio(bot):
    for name in ("al_ve_tut", "ridge"):
        with pytest.raises((PermissionError, strategies.NotEnoughData)):
            create_portfolio(
                bot.db,
                BY_NAME[name],
                bot.settings,
                bot.context(DAYS[0]),
                bot.moment(DAYS[0]),
                models=bot.folder,
                registry=bot.registry,
                purpose="VALIDATED",
            )
    assert bot.count("portfolios") == 0


def test_models_are_not_trained_on_too_little_data(bot):
    messages = set_up(
        bot.db, bot.settings, bot.context(DAYS[0]), bot.moment(DAYS[0]), models=bot.folder, registry=bot.registry
    )
    assert sum("veri yetersiz" in text for text in messages) == 2
    assert [row["name"] for row in active_portfolios(bot.db)] == list(BY_NAME)[:4]


def test_model_portfolio(bot, monkeypatch):
    monkeypatch.setattr(strategies, "MIN_TRAINING_SESSIONS", 100)
    bot.open(DAYS[0], "ridge")
    (row,) = active_portfolios(bot.db)
    assert row["model_status"] == "UNVALIDATED" and row["purpose"] == "RESEARCH"
    about = json.loads((bot.folder / f"{row['model_version']}.json").read_text(encoding="utf-8"))
    assert about["description"]["is_synthetic"] is True
    # The last label needs 21 further sessions, all of them before the version was frozen.
    assert date.fromisoformat(about["trained_until"]) < DAYS[0] - timedelta(days=21)
    bot.cycle(DAYS[0])
    signals = bot.db.rows("SELECT * FROM signals ORDER BY rank")
    assert len(signals) == 24 and {s["model_version"] for s in signals} == {row["model_version"]}
    assert bot.count("orders") == sum(s["weight"] > 0 for s in signals) == 10

    bot.registry.record(row["model_version"], Status.SUSPENDED, "drift")
    for current in DAYS[1:21]:
        bot.cycle(current)
    assert bot.count("decisions") == 1 and bot.count("risk_events", "code = 'model_stopped'") == 1

    path = bot.folder / f"{row['model_version']}.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"intercept":', '"intercept": '), encoding="utf-8")
    context = bot.context(DAYS[1])
    with pytest.raises(IntegrityError):
        strategies.load_model(bot.folder, row["model_version"], row["model_sha256"], context)


def test_recent_window_gives_the_same_inputs(data):
    context = build_context(CLOCK, "test", data, CLOCK.ready_at(DAYS[-1]), sectors={})
    short = compact_panel(until(data, DAYS[-1], context.history.close.index[-300]), ())
    full = compact_panel(data, ())
    day = pd.Timestamp(DAYS[-1])
    pd.testing.assert_frame_equal(short.loc[[day]], full.loc[[day]], rtol=1e-4)


def test_clock_going_backwards_is_refused(bot):
    bot.open(DAYS[5])
    with pytest.raises(RuntimeError, match="saat"):
        bot.cycle(DAYS[2])


def test_history_cannot_be_rewritten(bot):
    bot.open(DAYS[0])
    bot.cycle(DAYS[0])
    for statement in ("UPDATE valuations SET value = 1", "DELETE FROM signals", "DELETE FROM audit"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            bot.db.run(statement)


def test_synthetic_label(bot):
    assert any("SENTETİK" in text for text in bot.context(DAYS[0]).labels)
    assert pc.all(bot.data.provenance["is_synthetic"]).as_py()


def test_no_decision_while_halted(bot):
    bot.open(DAYS[0], "esit_agirlik")
    halt_all(bot.db, "deneme", bot.moment(DAYS[0], 1))
    assert bot.cycle(DAYS[0]).orders == 0
    assert bot.count("orders") == bot.count("decisions") == bot.count("signals") == 0


def test_a_halt_carried_over_by_a_restore_cancels_waiting_orders(bot):
    """A restored copy can hold orders that were approved before the halt."""
    bot.open(DAYS[0])
    bot.cycle(DAYS[0])
    bot.db.add("halts", scope=ALL, reason="deneme", since=CLOCK.ready_at(DAYS[0]).astimezone(timezone.utc).isoformat())
    bot.cycle(DAYS[1])
    assert bot.count("executions") == 0 and bot.count("orders", "status = 'IPTAL'") > 0


def test_time_alone_validates_nothing(bot, monkeypatch):
    monkeypatch.setattr(strategies, "MIN_TRAINING_SESSIONS", 50)
    days = [s.day for s in CLOCK.sessions if date(2025, 10, 1) <= s.day <= date(2026, 6, 30)][:130]
    bot.open(days[0], "ridge")
    for day in days:
        bot.cycle(day)
    (row,) = active_portfolios(bot.db)
    invented = prospective(bot.db, row, bot.context(days[-1]), bot.folder)
    assert invented["sessions"] == 0 and invented["processed"] == 129 and not invented["enough"]
    assert "sayılmaz" in outlook(invented)
    row = {**row, "is_synthetic": 0}  # the same record, as if the prices had been real
    result = prospective(bot.db, row, bot.context(days[-1]), bot.folder)
    assert result["enough"] and result["sessions"] == 129 and result["review_required"]
    assert bot.registry.status(row["model_version"]) is Status.UNVALIDATED and row["purpose"] == "RESEARCH"
    assert len(bot.registry.history(row["model_version"])) == 1
    last = bot.db.one("SELECT value FROM valuations ORDER BY session DESC")["value"]
    assert result["net_return"] == pytest.approx(last / 100_000 - 1)
    assert result["max_drawdown"] == pytest.approx(bot.db.one("SELECT min(drawdown) AS d FROM valuations")["d"])
    assert result["costs"] > 0 and result["drift"] >= 0 and result["decisions"] >= 5
    assert "tek başına doğrulama değildir" in outlook(result)


def test_a_validated_portfolio_needs_a_written_review(bot, monkeypatch):
    monkeypatch.setattr(strategies, "MIN_TRAINING_SESSIONS", 50)
    monkeypatch.setattr(ModelRegistry, "status", lambda *_: Status.VALIDATED)
    arguments = (bot.db, BY_NAME["ridge"], bot.settings, bot.context(DAYS[0]), bot.moment(DAYS[0]))
    options = {"models": bot.folder, "registry": bot.registry, "purpose": "VALIDATED"}
    with pytest.raises(PermissionError, match="yazılı"):
        create_portfolio(*arguments, **options, review=" ")
    create_portfolio(*arguments, **options, review="Kanıtlar incelendi")
    assert "Kanıtlar incelendi" in bot.db.one("SELECT detail FROM audit ORDER BY id DESC")["detail"]


def test_portfolios_do_not_influence_each_other(tmp_path, data):
    """The same strategy has the same history whether it runs alone or next to others, one of them broken."""
    histories = []
    for names in (("momentum",), ("al_ve_tut", "esit_agirlik", "momentum")):
        folder = tmp_path / str(len(names))
        folder.mkdir()
        bot = Bot(folder, data)
        for name in names:
            identifier = bot.open(DAYS[0], name)
        if len(names) > 1:
            bot.db.run("UPDATE strategy_versions SET config = '{}' WHERE name = 'al_ve_tut'")
        for day in DAYS[:12]:
            bot.cycle(day)
        query = "SELECT session, value, settled_cash FROM valuations WHERE portfolio_id = ? ORDER BY session"
        histories.append(bot.db.rows(query, [identifier]))
        assert len(names) == 1 or bot.count("halts") == 1
        bot.db.close()
    assert len(histories[0]) == 12 and histories[0] == histories[1]


@pytest.mark.parametrize("market", ["BIST", "US"])
def test_a_newer_finished_session_means_the_next_open_is_over(market):
    """This makes one half of the check in ``_Portfolio.process`` redundant; see docs/research/paper-trading.md."""
    clock = market_clock(market)
    for session, following in zip(clock.sessions, clock.sessions[1:]):
        assert session.closes < clock.ready_at(session.day) < following.opens < clock.ready_at(following.day)
