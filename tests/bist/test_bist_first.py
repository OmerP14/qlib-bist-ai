"""Borsa Istanbul as the primary market: defaults, official calendar and inputs without Qlib."""

import shutil
from datetime import date, datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
from test_import import TEMPLATE
from test_models import CODES, prepare, random_market

from qlib_bist.backtesting import ASSUMPTIONS
from qlib_bist.config.defaults import LANGUAGE, MARKET_DEFAULTS, PRIMARY_MARKET, RISK_PROFILE, SECONDARY_MARKET
from qlib_bist.data import check_quality, import_dataset
from qlib_bist.data.calendars import bist_calendar
from qlib_bist.data.synthetic import synthetic_market
from qlib_bist.markets import get_market
from qlib_bist.risk import PROFILES


def test_defaults():
    assert (PRIMARY_MARKET, SECONDARY_MARKET, LANGUAGE, RISK_PROFILE) == ("BIST", "US", "tr", "balanced")
    bist = MARKET_DEFAULTS["BIST"]
    assert (bist.universe, bist.universe_size, bist.currency, bist.capital) == ("XU100", 100, "TRY", 100_000)
    for code, defaults in MARKET_DEFAULTS.items():
        assert defaults.currency == get_market(code).currency == ASSUMPTIONS[code].currency
        assert defaults.capital == ASSUMPTIONS[code].capital
    assert bist.universe == get_market("BIST").benchmark and RISK_PROFILE in PROFILES


def test_bist_calendar():
    bist = get_market("BIST")
    rows = {
        row["date"]: row
        for row in bist_calendar(bist, date(2018, 1, 1), date(2027, 12, 31), provenance_id="x").to_pylist()
    }
    kinds = pd.Series({day: row["session_type"] for day, row in rows.items()})
    counts = kinds.groupby(lambda day: day.year).value_counts().unstack()
    assert counts["half"].tolist() == [2, 2, 2, 3, 2, 2, 2, 2, 3, 2]
    assert (counts["full"] + counts["half"]).between(244, 253).all()
    # Weekdays without trading, as counted in the official tables, plus five days in 2023.
    weekdays = kinds[[day.weekday() < 5 for day in kinds.index]]
    closed = (weekdays == "closed").groupby(lambda day: day.year).sum()
    assert closed.tolist() == [10, 12, 10, 12, 8, 12, 12, 10, 10, 11]
    # Religious holidays of one year in full.
    assert [
        str(day) for day in weekdays.index if day.year == 2026 and weekdays[day] != "full" and day.month in (3, 5)
    ] == [
        "2026-03-19",
        "2026-03-20",
        "2026-05-01",
        "2026-05-19",
        "2026-05-26",
        "2026-05-27",
        "2026-05-28",
        "2026-05-29",
    ]
    # Fixed national holidays are never sessions, in any year.
    for year in range(2018, 2028):
        for month, day in ((1, 1), (4, 23), (5, 1), (5, 19), (7, 15), (8, 30), (10, 29)):
            assert rows[date(year, month, day)]["session_type"] == "closed"
        eve = date(year, 10, 28)
        assert rows[eve]["session_type"] == ("closed" if eve.weekday() >= 5 else "half")
    # Earthquake closure of February 2023.
    assert [
        str(day)
        for day in kinds.index
        if day.year == 2023 and day.month == 2 and day.weekday() < 5 and kinds[day] == "closed"
    ] == ["2023-02-08", "2023-02-09", "2023-02-10", "2023-02-13", "2023-02-14"]
    zone = ZoneInfo("Europe/Istanbul")
    assert rows[date(2026, 10, 27)]["close_at"] == datetime(2026, 10, 27, 18, tzinfo=zone)
    assert rows[date(2026, 10, 28)]["close_at"] == datetime(2026, 10, 28, 12, 30, tzinfo=zone)
    for start, end in ((date(2017, 12, 31), date(2018, 2, 1)), (date(2027, 1, 1), date(2028, 1, 3))):
        with pytest.raises(ValueError, match="2018 to 2027"):
            bist_calendar(bist, start, end, provenance_id="x")
    with pytest.raises(ValueError, match="No built-in"):
        bist_calendar(get_market("US"), date(2026, 1, 1), date(2026, 2, 1), provenance_id="x")


def test_the_builtin_calendar_can_replace_a_calendar_file(tmp_path):
    dataset = tmp_path / "dataset"
    shutil.copytree(TEMPLATE, dataset)
    (dataset / "trading_calendar.csv").unlink()
    with (dataset / "dataset.toml").open("a", encoding="utf-8") as stream:
        stream.write("\n[builtin_calendar]\nstart = 2024-01-01\nend = 2024-03-29\n")
    data = import_dataset(dataset)
    assert data.trading_calendar.num_rows == 89
    assert any("resmi-tatil-gunleri" in source for source in data.provenance["source"].to_pylist())


def test_inputs_without_qlib_equal_those_from_qlib(tmp_path):
    from qlib_bist.models.features import build_panel
    from qlib_bist.models.panel import compact_panel, input_names

    _, data = prepare(tmp_path, random_market())
    expected, actual = build_panel(CODES, (5, 20)), compact_panel(data, (5, 20))
    assert len(input_names(actual)) == 28 and actual.index.equals(expected.index)
    expected = expected[list(actual)]
    same = np.isclose(actual, expected, rtol=2e-3, atol=2e-5, equal_nan=True)
    ranks = actual.columns.str.startswith("RANK_")
    assert same[:, ~ranks].all()
    # Shares with practically equal values can swap places, because Qlib stores prices with 32 bits.
    assert (~same[:, ranks]).mean() < 1e-3
    lagged = compact_panel(data, (5,), lags=3)
    change, earlier = (lagged[f"SEQ_RETURN_{lag}"].unstack()["S01"] for lag in ("00", "02"))
    np.testing.assert_allclose(earlier.iloc[2:], change.iloc[:-2], rtol=1e-6)


def test_synthetic_demo_market():
    data = synthetic_market(shares=5, end=date(2020, 12, 31))
    assert data.is_synthetic and data.market.code == "BIST"
    assert "error" not in check_quality(data)["severity"].to_pylist()
    assert data.daily_prices.equals(synthetic_market(shares=5, end=date(2020, 12, 31)).daily_prices)
