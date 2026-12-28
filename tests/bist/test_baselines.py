"""Baseline rules on invented prices. No result says anything about a real market."""

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from synthetic_market import SOURCE, build, synthetic_rows

from qlib_bist.config import RuntimePaths, init_qlib
from qlib_bist.data import describe_universe, export_qlib, save_snapshot
from qlib_bist.markets import TransactionCosts

START, END = date(2024, 1, 1), date(2025, 6, 30)
FIRST, LAST = date(2025, 2, 3), date(2025, 6, 27)
LIMIT_UP = date(2025, 3, 3)  # first session of a month
GROWTH = {"UP": 0.002, "FLAT": 0.0, "DOWN": -0.002, "SLOW": 0.001, "YOUNG": 0.004}
YOUNG_SINCE = date(2024, 12, 2)
COSTS = TransactionCosts("TRY", 0.001, 0.002, 0, date(2024, 1, 1), "invented for tests")


def market_rows(change=lambda instrument, day, close: close):
    """Shares that grow at constant rates, so that every correct decision is known in advance."""
    rows = synthetic_rows()
    days = [START + timedelta(days=n) for n in range((END - START).days + 1)]
    at = lambda day, hour: datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)  # noqa: E731
    rows["trading_calendar"] = [
        {
            "date": day,
            "session_type": "closed" if day.weekday() >= 5 else "full",
            "open_at": None if day.weekday() >= 5 else at(day, 7),
            "close_at": None if day.weekday() >= 5 else at(day, 15),
            "provenance_id": SOURCE,
        }
        for day in days
    ]
    first = {i: YOUNG_SINCE if i == "YOUNG" else START for i in GROWTH}
    template = rows["instruments"][0]
    rows["instruments"] = [
        {**template, "instrument_id": i, "symbol": i, "valid_from": first[i], "valid_to": None} for i in GROWTH
    ]
    rows["market_segments"] = [
        {**rows["market_segments"][0], "instrument_id": i, "valid_from": START, "valid_to": None} for i in GROWTH
    ]
    rows["price_limits"][0]["valid_from"] = START
    rows["corporate_actions"], rows["index_membership"] = [], []
    sessions = [day for day in days if day.weekday() < 5]
    rows["daily_prices"] = [
        {
            "instrument_id": i,
            "date": day,
            **dict.fromkeys(("open", "high", "low", "close"), change(i, day, 100 * (1 + rate) ** n)),
            "volume": 1_000_000,
            "turnover": None,
            "provenance_id": SOURCE,
        }
        for i, rate in GROWTH.items()
        for n, day in enumerate(sessions)
        if day >= first[i]
    ]
    return rows


@pytest.fixture
def start(tmp_path):
    def run(rows, name="m"):
        paths = RuntimePaths(tmp_path / name)
        data = build(rows)
        save_snapshot(data, paths.snapshots, name)
        manifest = init_qlib(export_qlib(paths.snapshots, name, paths.qlib_data), paths=paths)
        return manifest, describe_universe(data, "all", FIRST, LAST, expected_size=len(GROWTH))

    return run


def rule(name):
    from qlib_bist.strategies.baselines import BASELINES

    return next(r for r in BASELINES if r.name.startswith(name))


def holdings(monkeypatch, *arguments, **options):
    """Run a baseline and also return the shares held after every session."""
    from qlib.backtest.account import Account

    from qlib_bist.strategies.baselines import run_baseline

    held, original = {}, Account.update_bar_end

    def record(self, trade_start_time, *args, **kwargs):
        original(self, trade_start_time, *args, **kwargs)
        held[trade_start_time.date()] = self.current_position.get_stock_amount_dict()

    monkeypatch.setattr(Account, "update_bar_end", record)
    return run_baseline(*arguments, account=1_000_000, **options), held


def test_weights():
    from qlib_bist.strategies.baselines import BaselineRule

    scores = pd.Series({"D": 1.0, "C": np.nan, "B": 1.0, "A": -1.0})
    assert BaselineRule("x", "", 1).weights(scores) == {"D": 1 / 3, "B": 1 / 3, "A": 1 / 3}
    assert BaselineRule("x", "", 1, top=1).weights(scores) == {"B": 1.0}  # ties are resolved by name
    assert BaselineRule("x", "", 1, only_positive=True).weights(scores) == {"D": 1 / 3, "B": 1 / 3}
    assert BaselineRule("x", "", 1).weights(scores * np.nan) == {}


def test_rules_hold_the_expected_shares(start, monkeypatch):
    manifest, universe = start(market_rows())
    # YOUNG rises fastest, but has too little history for both rules.
    for name, expected in (("momentum", {"UP", "SLOW", "FLAT"}), ("above", {"UP", "SLOW"})):
        result, held = holdings(monkeypatch, rule(name), manifest, universe, COSTS)
        assert all(set(shares) == expected for shares in held.values()), name
        assert result.label.startswith("SYNTHETIC DATA") and result.currency == "TRY"


def test_buy_and_hold_result_matches_a_calculation_by_hand(start, monkeypatch):
    manifest, universe = start(market_rows())
    result, held = holdings(monkeypatch, rule("equal-weight, buy"), manifest, universe, COSTS)
    assert set(held[FIRST]) == set(GROWTH) and held[FIRST] == held[LAST]
    sessions = len(held) - 1
    growth = {i: (1 + rate) ** sessions for i, rate in GROWTH.items()}
    # Orders are sized with the previous close and filled at the close of the first session.
    spent = {i: 1_000_000 * 0.95 / 5 * (1 + rate) for i, rate in GROWTH.items()}
    expected = 1_000_000 - 1.001 * sum(spent.values()) + sum(spent[i] * growth[i] for i in GROWTH)
    assert result.account.iloc[-1] == pytest.approx(expected, rel=1e-3)
    assert result.costs == pytest.approx(0.001 * sum(spent.values()), rel=1e-3)
    assert len(result.account) == len(held) + 1


def test_monthly_rule_trades_only_on_the_first_session_of_a_month(start, monkeypatch):
    manifest, universe = start(market_rows())
    _, held = holdings(monkeypatch, rule("equal-weight, monthly"), manifest, universe, COSTS)
    days = list(held)
    changed = [day for before, day in zip(days, days[1:]) if held[before] != held[day]]
    assert changed == [date(2025, 3, 3), date(2025, 4, 1), date(2025, 5, 1), date(2025, 6, 2)]


def test_later_prices_do_not_change_earlier_decisions(start, monkeypatch):
    """The close on a trading day may change the fill price, but not which shares are chosen."""
    cutoff = date(2025, 4, 1)
    crash = lambda i, day, close: close * (
        1 if i != "UP" or day < cutoff else 0.81 if day == cutoff else 0.66
    )  # noqa: E731
    results = [
        holdings(monkeypatch, rule("above"), *start(market_rows(*change), f"m{n}"), COSTS)[1]
        for n, change in enumerate(((), (crash,)))
    ]
    before = [{day: shares for day, shares in held.items() if day <= cutoff} for held in results]
    assert before[0].keys() == before[1].keys()
    assert all(before[0][day] == before[1][day] for day in before[0] if day < cutoff)
    assert set(before[1][cutoff]) == {"UP", "SLOW"}  # the fall is not known yet
    assert set(results[1][date(2025, 5, 1)]) == {"SLOW"}  # and now it is


def test_shares_at_the_price_limit_are_not_bought(start, monkeypatch):
    # DOWN has lost weight since the purchase and would be bought, but closes at the 20% limit.
    jump = lambda i, day, close: close * (1.2 / 0.998 if i == "DOWN" and day >= LIMIT_UP else 1)  # noqa: E731
    manifest, universe = start(market_rows(jump))
    _, held = holdings(monkeypatch, rule("equal-weight, monthly"), manifest, universe, COSTS)
    previous = max(day for day in held if day < LIMIT_UP)
    assert held[LIMIT_UP]["DOWN"] == held[previous]["DOWN"]  # no trade at the limit
    assert held[LIMIT_UP]["UP"] != held[previous]["UP"]


def test_periods_that_cannot_be_simulated_are_refused(start):
    from dataclasses import replace

    from qlib_bist.strategies.baselines import run_baseline

    manifest, universe = start(market_rows())
    run = lambda **changes: run_baseline(  # noqa: E731
        rule("momentum"), manifest, replace(universe, **changes), COSTS, account=1000
    )
    with pytest.raises(ValueError, match="needs 253 sessions"):
        run(start=date(2024, 6, 3))
    with pytest.raises(ValueError, match="before the last session"):
        run(end=END)
    with pytest.raises(ValueError, match="does not belong"):
        run(is_synthetic=False)


def test_command_line_shows_the_label_and_the_assumed_costs(tmp_path, capsys):
    from qlib_bist.strategies.__main__ import main

    paths = RuntimePaths(tmp_path)
    save_snapshot(build(market_rows()), paths.snapshots, "cli")
    export_qlib(paths.snapshots, "cli", paths.qlib_data)
    period = ["--start", str(FIRST), "--end", str(LAST)]
    costs = ["--buy-rate", "0.001", "--sell-rate", "0.001", "--cost-source", "invented for tests"]
    assert main(["cli", *period, *costs], paths=paths) == 0
    output = capsys.readouterr().out
    assert output.startswith("SYNTHETIC DATA") and "(invented for tests)" in output
    assert "No dividends in the data" in output and "momentum 12-1" in output
    with pytest.raises(SystemExit):
        main(["cli", *period], paths=paths)  # costs have to be stated
