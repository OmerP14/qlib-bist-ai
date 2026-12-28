"""Schemas, quality checks, storage and bias disclosure, on invented data."""

import dataclasses
from datetime import date, datetime, timedelta, timezone

import duckdb
import pyarrow as pa
import pytest
from synthetic_market import (
    DELISTING_DAY,
    END,
    HALF_DAY,
    INDEX,
    INDEX_SIZE,
    SPLIT_DAY,
    START,
    SyntheticProvider,
    build,
    synthetic_rows,
)

from qlib_bist.data import (
    DataPermissionError,
    DataQualityError,
    SchemaError,
    SurvivorshipBiasError,
    check_quality,
    collect,
    describe_universe,
    load_snapshot,
    members_on,
    open_database,
    save_snapshot,
)

SIZES = {INDEX: INDEX_SIZE}


@pytest.fixture
def rows():
    return synthetic_rows()


def findings(rows, **kwargs):
    return {(row["dataset"], row["check"], row["severity"]) for row in check_quality(build(rows), **kwargs).to_pylist()}


def price(rows, instrument, day):
    return next(r for r in rows["daily_prices"] if (r["instrument_id"], r["date"]) == (instrument, day))


def test_clean_market_has_no_findings(rows):
    assert findings(rows, index_sizes=SIZES) == set()


# --- Schemas ---------------------------------------------------------------


def test_schema_violations_are_rejected(rows):
    data = build(rows)
    prices = data.daily_prices
    naive = pa.array([datetime(2024, 1, 1)] * data.corporate_actions.num_rows, pa.timestamp("us"))
    bad = {
        "missing": {"daily_prices": prices.drop_columns("volume")},
        "unexpected": {"daily_prices": prices.append_column("adjusted", prices["close"])},
        "null values": {"daily_prices": prices.set_column(5, "close", pa.nulls(prices.num_rows, pa.float64()))},
        "time zone": {"corporate_actions": data.corporate_actions.set_column(3, "announced_at", naive)},
        "unknown values": {"price_limits": data.price_limits.set_column(0, "segment", pa.array(["nasdaq"]))},
    }
    for message, change in bad.items():
        with pytest.raises(SchemaError, match=message):
            dataclasses.replace(data, **change)


# --- Quality checks: each test breaks exactly one thing ---------------------


def edit_price(**values):
    def change(rows):
        price(rows, "I-PLAIN", date(2024, 1, 10)).update(values)

    return change


def set_first(table, **values):
    return lambda rows: rows[table][0].update(values)


def duplicate(table):
    return lambda rows: rows[table].append(dict(rows[table][-1]))


def drop_price(rows):
    rows["daily_prices"].remove(price(rows, "I-PLAIN", date(2024, 1, 10)))


def add_price(day, instrument="I-PLAIN"):
    return lambda rows: rows["daily_prices"].append(
        {**rows["daily_prices"][0], "date": day, "instrument_id": instrument}
    )


def drop_calendar_day(rows):
    rows["trading_calendar"] = [r for r in rows["trading_calendar"] if r["date"] != date(2024, 1, 6)]


def half_day_with_reversed_times(rows):
    row = next(r for r in rows["trading_calendar"] if r["date"] == HALF_DAY)
    row["open_at"], row["close_at"] = row["close_at"], row["open_at"]


def add_real_source(rows):
    rows["provenance"].append({**rows["provenance"][0], "provenance_id": "real", "is_synthetic": False})


LATE = datetime(2024, 3, 20, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "change, dataset, check, severity",
    [
        (edit_price(high=1.0), "daily_prices", "invalid_ohlc", "error"),
        (edit_price(low=0.0), "daily_prices", "invalid_ohlc", "error"),
        (edit_price(open=float("nan")), "daily_prices", "invalid_ohlc", "error"),
        (edit_price(volume=-1), "daily_prices", "negative_volume", "error"),
        (drop_price, "daily_prices", "missing_observation", "warning"),
        (add_price(date(2024, 2, 14)), "daily_prices", "price_without_session", "error"),
        (duplicate("daily_prices"), "daily_prices", "duplicate_key", "error"),
        (duplicate("provenance"), "provenance", "duplicate_key", "error"),
        (drop_calendar_day, "trading_calendar", "calendar_gap", "error"),
        (half_day_with_reversed_times, "trading_calendar", "invalid_session_times", "error"),
        (set_first("corporate_actions", share_ratio=None), "corporate_actions", "incomplete_action", "error"),
        (set_first("corporate_actions", announced_at=LATE), "corporate_actions", "announced_after_effect", "error"),
        (set_first("index_membership", announced_at=LATE), "index_membership", "announced_after_effect", "error"),
        (set_first("instruments", valid_to=None), "instruments", "invalid_interval", "error"),
        (set_first("market_segments", valid_to=START), "market_segments", "invalid_interval", "error"),
        (set_first("daily_prices", provenance_id="?"), "daily_prices", "unknown_provenance", "error"),
        (add_real_source, "provenance", "mixed_synthetic_and_real", "error"),
    ],
)
def test_each_problem_is_reported(rows, change, dataset, check, severity):
    change(rows)
    assert (dataset, check, severity) in findings(rows)


def test_price_after_delisting_is_an_error(rows):
    add_price(DELISTING_DAY, "I-GONE")(rows)
    assert ("daily_prices", "price_outside_listing", "error") in findings(rows)


def test_split_without_a_corporate_action_is_reported(rows):
    rows["corporate_actions"] = [r for r in rows["corporate_actions"] if r["action_type"] != "split"]
    report = check_quality(build(rows)).to_pylist()
    assert [(r["check"], r["subject"], r["date"]) for r in report] == [("unexplained_price_jump", "I-SPLIT", SPLIT_DAY)]


def test_missing_price_limit_is_reported_instead_of_assumed(rows):
    rows["price_limits"] = []
    assert findings(rows) == {("price_limits", "limit_unknown", "warning")}


def test_session_dates_use_istanbul_time(rows):
    # 22:30 UTC is already the next day in Istanbul, so this notice came after the ex-date.
    ex_date = rows["corporate_actions"][0]["ex_date"]
    evening = datetime(ex_date.year, ex_date.month, ex_date.day, 20, 30, tzinfo=timezone.utc)
    rows["corporate_actions"][0]["announced_at"] = evening
    assert findings(rows) == set()
    rows["corporate_actions"][0]["announced_at"] = evening + timedelta(hours=2)
    assert ("corporate_actions", "announced_after_effect", "error") in findings(rows)


# --- Survivorship bias ------------------------------------------------------


def mark_as_real(rows):
    """Only to reach the branch for real data; nothing here is real."""
    rows["provenance"][0]["is_synthetic"] = False
    return build(rows)


def describe(data):
    return describe_universe(data, INDEX, START, END, expected_size=INDEX_SIZE)


def test_membership_is_point_in_time(rows):
    data = build(rows)
    assert members_on(data, INDEX, DELISTING_DAY - timedelta(days=1)) == {"I-PLAIN", "I-SPLIT", "I-GONE"}
    assert members_on(data, INDEX, DELISTING_DAY) == {"I-PLAIN", "I-SPLIT", "I-NEW"}


def test_synthetic_results_cannot_be_presented_as_performance(rows):
    disclosure = describe(build(rows))
    assert disclosure.label.startswith("SYNTHETIC DATA")
    with pytest.raises(SurvivorshipBiasError):
        disclosure.require_unbiased()


def test_complete_history_is_accepted(rows):
    disclosure = describe(mark_as_real(rows))
    assert disclosure.problems == ()
    disclosure.require_unbiased()


def use_only_current_members(rows):
    rows["index_membership"] = [r for r in rows["index_membership"] if r["valid_to"] is None]


def project_current_members_into_the_past(rows):
    use_only_current_members(rows)
    for row in rows["index_membership"]:
        row["valid_from"] = START


def remove_delisted_prices(rows):
    rows["daily_prices"] = [r for r in rows["daily_prices"] if r["instrument_id"] != "I-GONE"]


def shorten_calendar(rows):
    rows["trading_calendar"] = [r for r in rows["trading_calendar"] if r["date"] >= date(2024, 1, 15)]


@pytest.mark.parametrize(
    "change, problem",
    [
        (use_only_current_members, "membership is incomplete"),
        (project_current_members_into_the_past, "quality errors"),  # announced after the claimed entry
        (remove_delisted_prices, "1 members have no prices"),
        (shorten_calendar, "calendar does not cover"),
    ],
)
def test_biased_universes_are_labelled(rows, change, problem):
    change(rows)
    disclosure = describe(mark_as_real(rows))
    assert disclosure.label.startswith("BIASED UNIVERSE") and problem in disclosure.label
    with pytest.raises(SurvivorshipBiasError):
        disclosure.require_unbiased()


# --- Providers --------------------------------------------------------------


def test_collection_requires_confirmed_permission():
    assert collect(SyntheticProvider(), START, END).is_synthetic
    for permission in ("automated_access", "local_storage"):
        for answer in (None, False):
            provider = SyntheticProvider()
            provider.terms = dataclasses.replace(provider.terms, **{permission: answer})
            provider.fetch = lambda *_: pytest.fail("fetched without permission")
            with pytest.raises(DataPermissionError, match=permission):
                collect(provider, START, END)


# --- Storage ----------------------------------------------------------------


def test_snapshot_round_trip(rows, tmp_path):
    data = build(rows)
    report = save_snapshot(data, tmp_path, "first", index_sizes=SIZES)
    assert report.num_rows == 0
    loaded = load_snapshot(tmp_path, "first")
    assert all(loaded.tables()[name].equals(table) for name, table in data.tables().items())
    assert [path.name for path in tmp_path.iterdir()] == ["first"]


def test_snapshots_are_checked_and_never_replaced(rows, tmp_path):
    save_snapshot(build(rows), tmp_path, "first")
    with pytest.raises(FileExistsError):
        save_snapshot(build(rows), tmp_path, "first")
    for name in ("../outside", "", "a/b"):
        with pytest.raises(ValueError, match="Invalid snapshot name"):
            save_snapshot(build(rows), tmp_path, name)
    edit_price(high=1.0)(rows)
    with pytest.raises(DataQualityError):
        save_snapshot(build(rows), tmp_path, "second")
    assert [path.name for path in tmp_path.iterdir()] == ["first"]


def test_modified_snapshot_is_rejected(rows, tmp_path):
    save_snapshot(build(rows), tmp_path, "first")
    with (tmp_path / "first" / "daily_prices.parquet").open("ab") as stream:
        stream.write(b"x")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_snapshot(tmp_path, "first")


def test_database_cannot_reach_files_or_be_unlocked(rows, tmp_path):
    (tmp_path / "secret.csv").write_text("a\n1\n")
    with open_database(build(rows)) as database:
        assert database.execute("SELECT count(DISTINCT instrument_id) FROM daily_prices").fetchone() == (4,)
        for statement in (
            f"SELECT * FROM read_csv('{(tmp_path / 'secret.csv').as_posix()}')",
            f"COPY daily_prices TO '{(tmp_path / 'out.csv').as_posix()}'",
            "SET enable_external_access = true",
            "INSTALL httpfs",
        ):
            with pytest.raises(duckdb.Error):
                database.execute(statement)
