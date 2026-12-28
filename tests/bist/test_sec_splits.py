"""Confirmation of splits by filings and prices, on invented data."""

from datetime import date

import pandas as pd
import pytest

from qlib_bist.data.sec_splits import RatioFact, confirm_splits

DAYS = [day.date() for day in pd.bdate_range("2020-01-01", periods=6)]


def prices(*closes):
    return pd.DataFrame({"instrument_id": "A", "date": DAYS[: len(closes)], "open": closes, "close": closes})


def test_split_needs_a_filing_and_a_price_change():
    fact = RatioFact(4.0, date(2020, 1, 31), "0001")
    confirmed, unexplained = confirm_splits(prices(100, 102, 25.0, 25.3), {"A": [fact]})
    assert confirmed == [{"instrument_id": "A", "ex_date": DAYS[2], "share_ratio": 4.0, "accession": "0001"}]
    assert not unexplained
    assert confirm_splits(prices(100, 102, 101, 100), {"A": [fact]}) == ([], [])


@pytest.mark.parametrize(
    "facts",
    [
        [],
        [RatioFact(2.0, date(2020, 1, 31), "x")],
        [RatioFact(4.0, date(2015, 1, 31), "x")],
        [RatioFact(0.0, DAYS[2], "x")],
    ],
)
def test_a_change_without_a_matching_filing_is_only_reported(facts):
    confirmed, unexplained = confirm_splits(prices(100, 102, 25.0), {"A": facts})
    assert not confirmed and unexplained[0]["ratio"] == pytest.approx(4.08)


def test_reverse_split():
    confirmed, _ = confirm_splits(prices(10, 10, 30.5), {"A": [RatioFact(0.3333, date(2020, 2, 1), "x")]})
    assert confirmed[0]["share_ratio"] == 0.3333
