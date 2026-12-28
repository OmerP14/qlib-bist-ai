"""Start of the prospective evaluation, counting of sessions, readiness of data and settlement by date."""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pyarrow as pa
import pytest

from qlib_bist.colab import pipeline
from qlib_bist.config.paths import REPOSITORY_ROOT, RuntimePaths
from qlib_bist.data import SCHEMAS
from qlib_bist.data.synthetic import synthetic_market
from qlib_bist.models.governance import ModelRegistry
from qlib_bist.paper_trading import monitoring, readiness, scheduler
from qlib_bist.paper_trading.__main__ import PHRASE, main
from qlib_bist.paper_trading.database import Database
from qlib_bist.paper_trading.engine import active_portfolios, market_clock
from qlib_bist.paper_trading.readiness import DEMO, MISSING, OK, RESEARCH, TRAINING, WARNING, check_data
from qlib_bist.paper_trading.reports import outlook, prospective
from qlib_bist.paper_trading.scheduler import Runner
from qlib_bist.paper_trading.settings import load_settings
from qlib_bist.paper_trading.updates import store

EARLY = datetime(2026, 5, 1, tzinfo=ZoneInfo("Europe/Istanbul"))
BIST, ISTANBUL = market_clock("BIST"), ZoneInfo("Europe/Istanbul")
NOW = datetime(2026, 6, 30, 20, 0, tzinfo=ISTANBUL)


def as_real(data, actions=("split", "cash_dividend")):
    """Pretend that invented prices came from a permitted source, with corporate actions that change nothing."""
    source = data.provenance.to_pylist()
    rows = []
    for number, kind in enumerate(actions):
        row = dict.fromkeys(SCHEMAS["corporate_actions"].names)
        row.update(
            action_id=str(number),
            instrument_id="SYN000",
            action_type=kind,
            announced_at=datetime(2021, 1, 4, tzinfo=ISTANBUL),
            ex_date=date(2021, 2, 1),
            share_ratio=1.0001 if kind == "split" else None,
            cash_per_share=0.001 if kind == "cash_dividend" else None,
            provenance_id=source[0]["provenance_id"],
        )
        rows.append(row)
    return replace(
        data,
        provenance=pa.Table.from_pylist([{**row, "is_synthetic": False} for row in source], SCHEMAS["provenance"]),
        corporate_actions=pa.Table.from_pylist(rows, SCHEMAS["corporate_actions"]),
    )


@pytest.fixture(scope="module")
def invented():
    return synthetic_market(24, start=date(2021, 1, 4), seed=5)


@pytest.fixture(scope="module")
def enough(invented):
    return as_real(invented)


@pytest.fixture
def paths(tmp_path):
    return RuntimePaths(tmp_path / "var")


def stored(paths, data, *, sectors=True, at=NOW):
    """A real workspace with a source and prices, but nothing started."""
    paths.paper.mkdir(parents=True)
    if sectors:
        rows = "\n".join(f"SYN{n:03d},s{n % 6}" for n in range(24))
        (paths.paper / "sektorler-BIST.csv").write_text(f"instrument_id,sector\n{rows}\n", encoding="utf-8")
    db = Database(paths.paper / "paper.db")
    db.set_control("kaynak:BIST", json.dumps({"kind": "klasor", "folder": str(paths.root / "x")}))
    store(db, data, "test", at, snapshots=paths.snapshots, synthetic=False)
    return db


def runner_at(db, paths, moment=NOW):
    now = [moment]
    runner = Runner(db, paths, load_settings(paths.paper), now=lambda: now[0])
    runner.moment = now
    runner._veri = lambda market, session: ("TAMAMLANDI", "test")
    return runner


def begin(db, paths, now=NOW):
    runner = runner_at(db, paths, now)
    context = runner.context("BIST", now)
    folder = paths.paper / "modeller"
    return monitoring.start(db, runner.settings["BIST"], context, now, models=folder, registry=runner.registry)


# Readiness


def test_what_invented_data_are_good_for(invented):
    result = check_data(invented)
    assert result.reached(DEMO) and not result.reached(TRAINING) and not result.reached(RESEARCH)
    assert any("sentetik" in text for text in result.missing(TRAINING))


def test_enough_for_training_is_not_enough_for_research(enough):
    result = check_data(enough)
    states = {check.title: check.state for check in result.checks}
    assert result.reached(TRAINING) and not result.reached(RESEARCH)
    assert states["Tarihsel endeks üyeliği"] == states["Kapsam"] == states["Karşılaştırma endeksi"] == MISSING
    assert states["Temettü ve bölünmelerin tamlığı"] == WARNING  # nobody can see here whether a list is complete
    assert states["İşlem görmeyen eski hisseler"] == WARNING and states["Kurumsal işlemler"] == OK


def test_small_short_or_incomplete_data_cannot_train(invented, enough):
    assert not check_data(as_real(invented, actions=())).reached(TRAINING)
    assert not check_data(as_real(synthetic_market(19, start=date(2021, 1, 4)))).reached(TRAINING)
    assert not check_data(as_real(synthetic_market(24, start=date(2023, 1, 2)))).reached(TRAINING)
    table = enough.daily_prices.to_pandas()
    gaps = replace(enough, daily_prices=pa.Table.from_pandas(table[table.index % 10 > 0], preserve_index=False))
    assert not check_data(gaps).reached(TRAINING)
    # Half the price in two companies without a corporate action: a split that is missing in the data.
    for code in ("SYN003", "SYN004"):
        late = (table["instrument_id"] == code) & (table["date"] > date(2024, 5, 2))
        table.loc[late, ["open", "high", "low", "close"]] /= 2
    jumps = replace(enough, daily_prices=pa.Table.from_pandas(table, SCHEMAS["daily_prices"], preserve_index=False))
    assert any("sıçrama" in text for text in check_data(jumps).missing(TRAINING))


def test_a_large_move_blocks_only_where_price_limits_make_it_impossible(enough):
    table = enough.daily_prices.to_pandas()
    late = table["instrument_id"].isin(["SYN003", "SYN004"]) & (table["date"] > date(2024, 5, 2))
    table.loc[late, ["open", "high", "low", "close"]] /= 2
    prices = pa.Table.from_pandas(table, SCHEMAS["daily_prices"], preserve_index=False)
    none = {name: SCHEMAS[name].empty_table() for name in ("market_segments", "price_limits")}
    free = replace(enough, daily_prices=prices, market=replace(enough.market, segments=()), **none)
    states = {check.title: check.state for check in check_data(free).checks}
    assert states["Açıklanamayan fiyat sıçramaları"] == WARNING and "Pazar ve fiyat sınırı geçmişi" not in states


def test_the_limits_agree_with_the_notebooks():
    assert (readiness.RESEARCH_SHARES, readiness.RESEARCH_SESSIONS) == (
        pipeline.ADVANCED_SHARES,
        pipeline.ADVANCED_SESSIONS,
    )
    assert (readiness.MIN_TRAINING_SHARES, readiness.MIN_TRAINING_SESSIONS) == (
        pipeline.MIN_SHARES,
        pipeline.MIN_SESSIONS,
    )


def test_the_template_can_be_checked_without_saving(capsys, paths):
    folder = REPOSITORY_ROOT / "docs" / "data" / "template"
    assert main(["veri-kontrol", str(folder)], paths=paths) == 0
    shown = capsys.readouterr().out
    assert "HAYIR Güvenilir nicel araştırma" in shown and "Hiçbir şey kaydedilmedi" in shown
    assert not paths.root.exists()


# Start


def test_data_alone_start_nothing(paths, enough):
    with stored(paths, enough) as db:
        runner = runner_at(db, paths)
        messages = runner.run_once(markets=["BIST"])
        assert any("başlatılmadı" in text for text in messages)
        assert not active_portfolios(db) and not list(paths.paper.glob("modeller/*"))
        with pytest.raises(monitoring.NotSuitable, match="izlemeyi-baslat"):
            monitoring.require_started(db, "BIST")


def test_the_user_starts_six_portfolios_and_the_waiting_cycle_runs_at_once(paths, enough):
    with stored(paths, enough) as db:
        runner = runner_at(db, paths)
        runner.run_once(markets=["BIST"])
        assert len(begin(db, paths)) == 6 and len(active_portfolios(db, "BIST")) == 6
        runner.run_once(markets=["BIST"])
        assert db.one("SELECT status FROM job_runs WHERE job = 'dongu'")["status"] == "TAMAMLANDI"
        assert monitoring.started(db, "BIST")["snapshot"] == "test" and monitoring.started(db, "US") is None
        assert len(db.rows("SELECT * FROM audit WHERE action = 'izleme başlatıldı'")) == 1
        for row in active_portfolios(db, "BIST"):
            result = prospective(db, row, None, now=NOW)
            assert (result["sessions"], result["processed"], result["enough"]) == (0, 0, False)


def partly(data):
    """A delivery in which five prices of the last session are still missing."""
    table = as_real(data).daily_prices.to_pandas()
    late = (table["date"] == NOW.date()) & (table["instrument_id"] < "SYN005")
    prices = pa.Table.from_pandas(table[~late], SCHEMAS["daily_prices"], preserve_index=False)
    return replace(as_real(data), daily_prices=prices)


@pytest.mark.parametrize(
    "change, days, sectors, reason",
    [
        (lambda data: as_real(data, actions=()), 0, True, "Kurumsal işlemler"),
        (as_real, 1, True, "güncel değil"),
        (partly, 0, True, "24 hisseden yalnızca 19"),
        (as_real, 0, False, "Sektörü bilinen"),
    ],
)
def test_unsuitable_data_do_not_start_the_clock(paths, invented, change, days, sectors, reason):
    with stored(paths, change(invented), sectors=sectors) as db:
        with pytest.raises(monitoring.NotSuitable, match=reason):
            begin(db, paths, NOW + timedelta(days=days))
        assert monitoring.started(db, "BIST") is None and not active_portfolios(db)


def test_the_command_needs_the_phrase(paths, enough, capsys):
    stored(paths, enough).close()
    command = ["izlemeyi-baslat", "BIST", "--onay"]
    assert main([*command, "evet"], paths=paths, now=lambda: NOW) == 1
    with Database(paths.paper / "paper.db") as db:
        assert not active_portfolios(db)
    assert main([*command, PHRASE], paths=paths, now=lambda: NOW) == 0
    assert main([*command, PHRASE], paths=paths, now=lambda: NOW) == 0
    assert "zaten" in capsys.readouterr().out
    with Database(paths.paper / "paper.db") as db:
        assert len(active_portfolios(db)) == 6


# Counting


def test_late_and_open_sessions_are_missed(paths, enough):
    first = date(2026, 6, 15)
    days = [session.day for session in BIST.sessions if first <= session.day <= date(2026, 6, 24)]
    with stored(paths, enough, at=EARLY) as db:
        monitoring.authorise(db, "BIST", BIST.ready_at(first), "test")
        runner = runner_at(db, paths)
        for number, day in enumerate(days[:6]):
            if number != 3:  # the computer is off for one evening and until after the next opening
                runner.moment[0] = BIST.ready_at(day) + timedelta(minutes=5)
                runner.run_once(markets=["BIST"])
        row = next(row for row in active_portfolios(db, "BIST") if row["name"] == "momentum")
        result = prospective(db, row, None)
        assert (result["processed"], result["sessions"], result["missed_sessions"]) == (5, 4, 1)
        assert result["missed_days"] == [str(days[3])]
        open_too = prospective(db, row, None, now=BIST.session(days[7]).opens)  # nobody was there on day 6
        assert open_too["missed_days"] == [str(days[3]), str(days[6])] and open_too["sessions"] == 4
        before = prospective(db, row, None, now=BIST.ready_at(days[6]))  # there is still time
        assert before["missed_sessions"] == 1
        assert "Kaçırılan seans: 1" in outlook(result)
        counts = monitoring.reliability(db, "BIST", str(first))
        assert counts["completed"] == counts["jobs"] == 5 * 3 + 1 and counts["failed"] == 0  # and one weekly report


def test_monthly_report(paths, enough):
    with stored(paths, enough, at=EARLY) as db:
        monitoring.authorise(db, "BIST", EARLY, "test")
        runner = runner_at(db, paths)
        for day in (date(2026, 5, 25), date(2026, 5, 26), date(2026, 6, 1)):
            runner.moment[0] = BIST.ready_at(day) + timedelta(minutes=5)
            runner.run_once(markets=["BIST"])
        files = sorted(path.name for path in (paths.paper / "raporlar").glob("*-aylik.md"))
        assert files == ["BIST-2026-05-26-aylik.md"]  # the holiday of Kurban follows
        text = (paths.paper / "raporlar" / files[0]).read_text(encoding="utf-8")
        assert text.startswith("# Aylık rapor") and "Ayın sanal K/Z" in text and "Zamanlanmış işler" in text
        assert scheduler.JOBS[-1] == "aylik" and BIST.ends_month(date(2026, 6, 30))


def test_ratios_are_those_of_the_reference_calculation(paths, enough):
    days = [session.day for session in BIST.sessions if date(2026, 5, 4) <= session.day <= date(2026, 6, 12)]
    with stored(paths, enough, at=EARLY) as db:
        monitoring.authorise(db, "BIST", BIST.ready_at(days[0]), "test")
        runner = runner_at(db, paths)
        for day in days:
            runner.moment[0] = BIST.ready_at(day) + timedelta(minutes=5)
            runner.run_once(markets=["BIST"])
        row = active_portfolios(db, "BIST")[0]
        values = [
            v["value"]
            for v in db.rows("SELECT value FROM valuations WHERE portfolio_id = ? ORDER BY session", [row["id"]])
        ]
        import numpy as np

        returns = np.diff(values) / values[:-1]
        figures = monitoring.risk_adjusted(db, row)
        assert len(values) > monitoring.MIN_SESSIONS
        assert figures["volatility"] == pytest.approx(returns.std(ddof=1) * 252**0.5)
        assert figures["sharpe"] == pytest.approx(returns.mean() / returns.std(ddof=1) * 252**0.5)
        db.run("DELETE FROM job_runs")
        young = {**row, "id": -1}
        assert set(monitoring.risk_adjusted(db, young).values()) == {None}


def test_starting_does_not_change_a_model_status(paths, enough):
    with stored(paths, enough) as db:
        begin(db, paths)
        registry = ModelRegistry(paths.models / "registry.jsonl")
        versions = [row["model_version"] for row in active_portfolios(db) if row["model_version"]]
        assert len(versions) == 2 and {registry.status(version).value for version in versions} == {"UNVALIDATED"}
    assert not Path(paths.models / "x").exists()
