"""A small invented market. Names, prices, holidays and events are fictional and must never be shown as BIST data."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pyarrow as pa

from qlib_bist.data import SCHEMAS, MarketData, ProviderTerms
from qlib_bist.markets import get_market

START, END = date(2024, 1, 1), date(2024, 3, 29)
HOLIDAYS = {date(2024, 1, 1), date(2024, 2, 14)}
HALF_DAY = date(2024, 2, 13)
SPLIT_DAY = date(2024, 2, 5)
DIVIDEND_DAY = date(2024, 3, 4)
DELISTING_DAY = date(2024, 2, 20)
INDEX, INDEX_SIZE = "SYNX", 3
SOURCE = "synthetic-1"


def _moment(day, hour):
    return datetime.combine(day, time(hour), ZoneInfo("Europe/Istanbul"))


def _announced(day):
    return datetime.combine(day - timedelta(days=10), time(15), timezone.utc)


def _calendar():
    for offset in range((END - START).days + 1):
        day = START + timedelta(days=offset)
        closed = day.weekday() >= 5 or day in HOLIDAYS
        kind = "closed" if closed else "half" if day == HALF_DAY else "full"
        yield {
            "date": day,
            "session_type": kind,
            "open_at": None if closed else _moment(day, 10),
            "close_at": None if closed else _moment(day, 13 if kind == "half" else 18),
        }


def _prices(instrument, seed, days):
    random, close = np.random.default_rng(seed), 50.0
    for day in days:
        opening = close / 2 if (instrument, day) == ("I-SPLIT", SPLIT_DAY) else close
        close = opening * (1 + random.uniform(-0.02, 0.02))
        yield {
            "instrument_id": instrument,
            "date": day,
            "open": opening,
            "high": max(opening, close) * 1.001,
            "low": min(opening, close) * 0.999,
            "close": close,
            "volume": 1000,
            "turnover": 1000 * close,
        }


def synthetic_rows():
    """Return {table name: list of rows}, which tests may change before building ``MarketData``."""
    calendar = list(_calendar())
    sessions = [row["date"] for row in calendar if row["session_type"] != "closed"]
    # Instrument: (index entry, index exit)
    members = {
        "I-PLAIN": (START, None),
        "I-SPLIT": (START, None),
        "I-GONE": (START, DELISTING_DAY),
        "I-NEW": (DELISTING_DAY, None),
    }
    change = date(2024, 3, 1)
    tickers = [
        ("I-PLAIN", "SYNA", START, change),
        ("I-PLAIN", "SYNAA", change, None),
        ("I-SPLIT", "SYNB", START, None),
        ("I-GONE", "SYNC", START, DELISTING_DAY),
        ("I-NEW", "SYND", START, None),
    ]
    action = {"share_ratio": None, "cash_per_share": None, "subscription_price": None}
    rows = {
        "instruments": [
            {
                "instrument_id": i,
                "symbol": s,
                "exchange": "XIST",
                "kind": "share",
                "name": f"Synthetic {s}",
                "isin": None,
                "valid_from": a,
                "valid_to": b,
            }
            for i, s, a, b in tickers
        ],
        "daily_prices": [
            row
            for seed, instrument in enumerate(members)
            for row in _prices(instrument, seed, [d for d in sessions if instrument != "I-GONE" or d < DELISTING_DAY])
        ],
        "trading_calendar": calendar,
        "corporate_actions": [
            {
                **action,
                "action_id": "A1",
                "instrument_id": "I-SPLIT",
                "action_type": "split",
                "announced_at": _announced(SPLIT_DAY),
                "ex_date": SPLIT_DAY,
                "share_ratio": 2.0,
            },
            {
                **action,
                "action_id": "A2",
                "instrument_id": "I-PLAIN",
                "action_type": "cash_dividend",
                "announced_at": _announced(DIVIDEND_DAY),
                "ex_date": DIVIDEND_DAY,
                "cash_per_share": 0.5,
            },
        ],
        "index_membership": [
            {
                "index_code": INDEX,
                "instrument_id": instrument,
                "announced_at": _announced(entry),
                "valid_from": entry,
                "valid_to": leave,
            }
            for instrument, (entry, leave) in members.items()
        ],
        "market_segments": [
            {"instrument_id": instrument, "segment": "yildiz", "valid_from": START, "valid_to": None}
            for instrument in members
        ],
        "price_limits": [{"segment": "yildiz", "limit_ratio": 0.2, "valid_from": START, "valid_to": None}],
        "provenance": [
            {
                "provider": "synthetic",
                "source": "tests/bist/synthetic_market.py",
                "retrieved_at": datetime(2024, 4, 1, tzinfo=timezone.utc),
                "content_sha256": None,
                "terms_url": None,
                "redistribution_allowed": True,
                "is_synthetic": True,
            }
        ],
    }
    for table in rows.values():
        for row in table:
            row["provenance_id"] = SOURCE
    return rows


def price(rows, instrument, day):
    """Return the one price row of ``instrument`` on ``day``."""
    return next(r for r in rows["daily_prices"] if (r["instrument_id"], r["date"]) == (instrument, day))


def build(rows, market="BIST"):
    return MarketData(
        market=get_market(market), **{name: pa.Table.from_pylist(rows[name], schema=SCHEMAS[name]) for name in SCHEMAS}
    )


class SyntheticProvider:
    """Reference implementation of ``MarketDataProvider``."""

    terms = ProviderTerms(
        provider="synthetic",
        terms_url="tests/bist/synthetic_market.py",
        checked_on=date(2026, 12, 28),
        automated_access=True,
        local_storage=True,
        redistribution=True,
        commercial_use=True,
        evidence="Generated by this repository",
    )

    market = get_market("BIST")

    def fetch(self, start, end):
        return build(synthetic_rows()).tables()
