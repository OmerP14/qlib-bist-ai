"""Conversion to Qlib's format, checked against the source data and against Qlib's own reader."""

import dataclasses
import json
from datetime import date

import numpy as np
import pandas as pd
import pytest
from synthetic_market import DELISTING_DAY, DIVIDEND_DAY, END, HALF_DAY, SPLIT_DAY, build, price, synthetic_rows

from qlib_bist.data import ExportError, SchemaError, export_qlib, save_snapshot, verify_export
from qlib_bist.data.qlib_export import adjustment_factors
from qlib_bist.markets import MarketSpec, TransactionCosts, exchange_kwargs, get_market, register_market

HALTED = date(2024, 1, 17)
LISTING_DAY = date(2024, 1, 8)


def _rows():
    rows = synthetic_rows()
    rows["daily_prices"].remove(price(rows, "I-PLAIN", HALTED))
    # I-NEW is listed a week after the calendar starts.
    rows["daily_prices"] = [
        r for r in rows["daily_prices"] if r["instrument_id"] != "I-NEW" or r["date"] >= LISTING_DAY
    ]
    next(r for r in rows["instruments"] if r["instrument_id"] == "I-NEW")["valid_from"] = LISTING_DAY
    limit_up = price(rows, "I-NEW", date(2024, 3, 11))
    previous = price(rows, "I-NEW", date(2024, 3, 8))["close"]
    later = [r for r in rows["daily_prices"] if r["instrument_id"] == "I-NEW" and r["date"] >= limit_up["date"]]
    ratio = previous * 1.2 / limit_up["close"]
    for row in later:
        for field in ("open", "high", "low", "close", "turnover"):
            row[field] *= ratio
    level = {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 0, "turnover": None}
    source = rows["instruments"][0]
    rows["instruments"].append({**source, "instrument_id": "SYNX", "symbol": "SYNX", "kind": "index", "valid_to": None})
    rows["daily_prices"] += [
        {**level, "instrument_id": "SYNX", "date": r["date"], "provenance_id": source["provenance_id"]}
        for r in rows["trading_calendar"]
        if r["session_type"] != "closed"
    ]
    return rows


@pytest.fixture(scope="module")
def pipeline(tmp_path_factory):
    from qlib_bist.config import RuntimePaths, init_qlib

    data = build(_rows())
    paths = RuntimePaths(tmp_path_factory.mktemp("var"))
    save_snapshot(data, paths.snapshots, "market")
    directory = export_qlib(paths.snapshots, "market", paths.qlib_data)
    init_qlib(directory, paths=paths)
    return data, paths, directory


@pytest.fixture
def frame(pipeline):
    from qlib.data import D

    fields = ["open", "high", "low", "close", "volume", "factor", "change", "vwap", "limit"]
    result = D.features(D.instruments("all"), [f"${field}" for field in fields], freq="day")
    result.columns = fields
    return result


# The module above and test_qlib_smoke each initialise Qlib; run this module's Qlib tests on its own data.
@pytest.fixture(autouse=True)
def _own_data(request):
    if "pipeline" in request.fixturenames:
        from qlib_bist.config import init_qlib

        _, paths, directory = request.getfixturevalue("pipeline")
        init_qlib(directory, paths=paths)


def test_every_source_value_is_recovered_through_qlib(pipeline, frame):
    source = pipeline[0].daily_prices.to_pandas(date_as_object=True)
    source = source[source["instrument_id"] != "SYNX"]
    source.index = pd.MultiIndex.from_arrays([source["instrument_id"], pd.to_datetime(source["date"])])
    read = frame.dropna(subset="close")
    assert len(read) == len(source)
    read = read.loc[source.index]
    for field in ("open", "high", "low", "close"):
        np.testing.assert_allclose(read[field] / read["factor"], source[field], rtol=1e-6)
    np.testing.assert_allclose(read["volume"] * read["factor"], source["volume"], rtol=1e-6)
    np.testing.assert_allclose(read["vwap"] / read["factor"], source["turnover"] / source["volume"], rtol=1e-6)
    assert (read["limit"] == np.float32(0.2)).all()


def test_split_and_dividend_do_not_look_like_returns(frame):
    source = {(r["instrument_id"], r["date"]): r for r in _rows()["daily_prices"]}
    split = frame.loc[("I-SPLIT", str(SPLIT_DAY))]
    before = source["I-SPLIT", date(2024, 2, 2)]["close"]
    assert split["factor"] == pytest.approx(2)
    assert split["change"] == pytest.approx(source["I-SPLIT", SPLIT_DAY]["close"] / (before / 2) - 1, abs=1e-6)
    before = source["I-PLAIN", date(2024, 3, 1)]["close"]
    dividend = frame.loc[("I-PLAIN", str(DIVIDEND_DAY))]
    assert dividend["factor"] == pytest.approx(before / (before - 0.5))
    assert dividend["change"] == pytest.approx(source["I-PLAIN", DIVIDEND_DAY]["close"] / (before - 0.5) - 1, abs=1e-6)


def test_calendar_and_dates(pipeline, frame):
    from qlib.data import D

    calendar = [day.date() for day in D.calendar(freq="day")]
    expected = [r["date"] for r in _rows()["trading_calendar"] if r["session_type"] != "closed"]
    assert calendar == expected and HALF_DAY in calendar and date(2024, 2, 14) not in calendar
    assert calendar[-1] == END
    halted = frame.loc[("I-PLAIN", str(HALTED))]
    assert halted.isna().all()  # visible as a gap, not filled


def test_instrument_lists_are_point_in_time(pipeline):
    from qlib.data import D

    def listed(name, start, end):
        return set(D.list_instruments(D.instruments(name), start_time=start, end_time=end, as_list=True))

    assert "SYNX" not in listed("all", "2024-01-02", "2024-03-29")
    assert "I-NEW" not in listed("all", "2024-01-02", "2024-01-05")
    assert listed("indices", "2024-01-02", "2024-03-29") == {"SYNX"}
    assert listed("synx", "2024-01-02", "2024-02-19") == {"I-PLAIN", "I-SPLIT", "I-GONE"}
    assert listed("synx", str(DELISTING_DAY), "2024-03-29") == {"I-PLAIN", "I-SPLIT", "I-NEW"}
    assert "I-GONE" not in listed("all", str(DELISTING_DAY), "2024-03-29")


def test_conversion_is_deterministic(pipeline, tmp_path):
    _, paths, first = pipeline
    second = export_qlib(paths.snapshots, "market", tmp_path)
    files = sorted(p.relative_to(first) for p in first.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(second) for p in second.rglob("*") if p.is_file())
    assert all((first / name).read_bytes() == (second / name).read_bytes() for name in files)


def test_later_data_does_not_change_earlier_values(pipeline, tmp_path):
    """An export made before the split must agree with one made after it."""
    cutoff = date(2024, 1, 31)
    rows = _rows()
    for table in ("daily_prices", "trading_calendar"):
        rows[table] = [r for r in rows[table] if r["date"] <= cutoff]
    rows["corporate_actions"] = []
    save_snapshot(build(rows), tmp_path / "s", "early")
    early = export_qlib(tmp_path / "s", "early", tmp_path / "q")
    for path in early.glob("features/*/*.bin"):
        content = path.read_bytes()
        assert (pipeline[2] / path.relative_to(early)).read_bytes()[: len(content)] == content


def test_modified_or_foreign_data_is_refused(pipeline, tmp_path):
    _, paths, _ = pipeline
    copy = export_qlib(paths.snapshots, "market", tmp_path)
    manifest = verify_export(copy)
    assert manifest["is_synthetic"] and manifest["label"].startswith("SYNTHETIC DATA")
    assert (manifest["market"], manifest["currency"]) == ("BIST", "TRY")
    assert [s["symbol"] for s in manifest["symbols"]["I-PLAIN"]] == ["SYNA", "SYNAA"]
    (copy / "extra.txt").write_text("x")
    with pytest.raises(ExportError, match="added"):
        verify_export(copy)
    (copy / "extra.txt").unlink()
    path = copy / "features" / "i-plain" / "close.day.bin"
    path.write_bytes(path.read_bytes()[:-4] + b"\0\0\0\0")
    with pytest.raises(ExportError, match="SHA-256 mismatch"):
        verify_export(copy)


# --- Adjustment arithmetic, by hand -----------------------------------------


def _factors(*actions):
    columns = ["action_id", "action_type", "ex_date", "share_ratio", "cash_per_share", "subscription_price"]
    days = [date(2024, 1, day) for day in (2, 3, 4, 5)]
    frame = pd.DataFrame([(str(i), *action) for i, action in enumerate(actions)], columns=columns)
    return adjustment_factors(pd.Series([100.0, 100.0, 50.0, 50.0], index=days), frame).tolist()


NEXT = date(2024, 1, 4)


@pytest.mark.parametrize(
    "actions, reference",
    [
        ([("split", NEXT, 2, None, None)], 50),
        ([("bonus_issue", NEXT, 1.25, None, None)], 80),
        ([("split", NEXT, 0.1, None, None)], 1000),
        ([("cash_dividend", NEXT, None, 5, None)], 95),
        ([("rights_issue", NEXT, 1.5, None, 40)], (100 + 0.5 * 40) / 1.5),
        # Together on one day: (100 - 10 + 40) / (1 + 1 + 1)
        (
            [
                ("cash_dividend", NEXT, None, 10, None),
                ("bonus_issue", NEXT, 2, None, None),
                ("rights_issue", NEXT, 2, None, 40),
            ],
            130 / 3,
        ),
    ],
)
def test_reference_price(actions, reference):
    assert _factors(*actions) == pytest.approx([1, 1, 100 / reference, 100 / reference])


def test_events_during_a_halt_are_applied_in_order():
    days = [date(2024, 1, 2), date(2024, 1, 9)]
    actions = pd.DataFrame(
        [("a", "split", date(2024, 1, 4), 2, None, None), ("b", "cash_dividend", date(2024, 1, 5), None, 5, None)],
        columns=["action_id", "action_type", "ex_date", "share_ratio", "cash_per_share", "subscription_price"],
    )
    # 100 -> 50 after the split -> 45 after the dividend
    assert adjustment_factors(pd.Series([100.0, 45.0], index=days), actions).tolist() == pytest.approx([1, 100 / 45])


@pytest.mark.parametrize("action", [("merger", NEXT, 2, None, None), ("cash_dividend", NEXT, None, 150, None)])
def test_events_that_need_a_guess_are_refused(action):
    with pytest.raises(ExportError):
        _factors(action)


def test_unsafe_names_are_refused(tmp_path):
    for bad in ("../X", "a b", "x"):
        rows = synthetic_rows()
        for table in rows.values():
            for row in table:
                if row.get("instrument_id") == "I-NEW":
                    row["instrument_id"] = bad
        name = f"s{abs(hash(bad))}"
        save_snapshot(build(rows), tmp_path / "s", name)
        with pytest.raises(ExportError, match="capital letters"):
            export_qlib(tmp_path / "s", name, tmp_path / "q")
    assert list((tmp_path / "q").iterdir()) == []


# --- Markets and back-test rules --------------------------------------------

COSTS = TransactionCosts("TRY", 0.002, 0.003, 0, date(2024, 1, 1), "invented for tests")


def test_markets_are_separate():
    assert (get_market("BIST").currency, get_market("NYSE").currency) == ("TRY", "USD")
    assert get_market("US").exchanges == ("XNAS", "XNYS", "ARCX")
    with pytest.raises(ValueError, match="Costs are in TRY"):
        exchange_kwargs(get_market("NASDAQ"), COSTS)
    with pytest.raises(SchemaError, match="exchange"):
        build(synthetic_rows(), "NASDAQ")
    with pytest.raises(ValueError, match="Unknown market"):
        get_market("XETRA")
    custom = MarketSpec("TEST", ("XTST",), "EUR", "Europe/Berlin", "TSTX", 1, 2, ((0.0, 0.01),))
    register_market(custom)
    register_market(custom)
    assert get_market("TEST") is custom
    with pytest.raises(ValueError, match="defined differently"):
        register_market(dataclasses.replace(custom, currency="USD"))


def test_backtest_uses_market_costs_and_price_limits(pipeline):
    from qlib.backtest.decision import OrderDir
    from qlib.backtest.exchange import Exchange

    exchange = Exchange(
        start_time="2024-03-01", end_time="2024-03-28", codes="all", **exchange_kwargs(get_market("BIST"), COSTS)
    )
    day, normal = pd.Timestamp("2024-03-11"), pd.Timestamp("2024-03-12")
    assert exchange.check_stock_limit("I-NEW", day, day, OrderDir.BUY)  # closed 20% up: cannot be bought
    assert not exchange.check_stock_limit("I-NEW", day, day, OrderDir.SELL)
    assert not exchange.check_stock_limit("I-NEW", normal, normal, OrderDir.BUY)
    assert (exchange.open_cost, exchange.close_cost, exchange.trade_unit) == (0.002, 0.003, 1)


def test_manifest_is_plain_json(pipeline):
    assert json.loads((pipeline[2] / "qlib_bist.json").read_text(encoding="utf-8"))["snapshot"]["name"] == "market"
