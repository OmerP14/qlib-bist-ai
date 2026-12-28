"""Trading calendars built from official holiday lists.

Only dates that were checked against an official publication are included. Asking
for a period outside them is an error, never a guess. For Borsa Istanbul no list
is included yet, so its calendar has to be imported.
"""

from datetime import date, datetime, time, timedelta, timezone
from typing import AbstractSet, Any, Dict, List
from zoneinfo import ZoneInfo

import pyarrow as pa

from qlib_bist.markets import MarketSpec

from .schemas import SCHEMAS

US_SOURCE = (
    "https://ir.theice.com/press/news-details/2023/NYSE-Group-Announces-2024-2025-and-2026-Holiday-and-Early-Closings-Calendar/default.aspx ; "
    "https://ir.theice.com/press/news-details/2025/NYSE-Group-Announces-2026-2027-and-2028-Holiday-and-Early-Closings-Calendar/default.aspx ; "
    "https://www.nasdaq.com/articles/stock-market-will-be-closed-january-9-2025"
)
US_YEARS = range(2024, 2028)
_US_CLOSED = """
2024-01-01 2024-01-15 2024-02-19 2024-03-29 2024-05-27 2024-06-19 2024-07-04 2024-09-02 2024-11-28 2024-12-25
2025-01-01 2025-01-09 2025-01-20 2025-02-17 2025-04-18 2025-05-26 2025-06-19 2025-07-04 2025-09-01 2025-11-27 2025-12-25
2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25 2026-06-19 2026-07-03 2026-09-07 2026-11-26 2026-12-25
2027-01-01 2027-01-18 2027-02-15 2027-03-26 2027-05-31 2027-06-18 2027-07-05 2027-09-06 2027-11-25 2027-12-24
"""
_US_EARLY = """
2024-07-03 2024-11-29 2024-12-24 2025-07-03 2025-11-28 2025-12-24 2026-11-27 2026-12-24 2027-11-26
"""


def session_time(day: date, clock: time, zone: str) -> datetime:
    """Return the UTC time at which an exchange clock in ``zone`` shows ``clock`` on ``day``."""
    return datetime.combine(day, clock, ZoneInfo(zone)).astimezone(timezone.utc)


def build_calendar(
    market: MarketSpec,
    start: date,
    end: date,
    *,
    closed: AbstractSet[date],
    half: AbstractSet[date],
    opens: time,
    closes: time,
    half_closes: time,
    provenance_id: str,
) -> pa.Table:
    """Build a Monday-to-Friday calendar from explicit lists of closed and half days."""
    rows: List[Dict[str, Any]] = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        kind = "closed" if day.weekday() >= 5 or day in closed else "half" if day in half else "full"
        is_open = kind != "closed"
        close = half_closes if kind == "half" else closes
        rows.append(
            {
                "date": day,
                "session_type": kind,
                "open_at": session_time(day, opens, market.timezone) if is_open else None,
                "close_at": session_time(day, close, market.timezone) if is_open else None,
                "provenance_id": provenance_id,
            }
        )
    return pa.Table.from_pylist(rows, schema=SCHEMAS["trading_calendar"])


def us_calendar(market: MarketSpec, start: date, end: date, *, provenance_id: str) -> pa.Table:
    """Return the official NYSE and Nasdaq calendar for a period inside ``US_YEARS``."""
    if not set(market.exchanges) <= {"XNAS", "XNYS"}:
        raise ValueError(f"No built-in calendar for {market.code}")
    if end < start or start.year not in US_YEARS or end.year not in US_YEARS:
        raise ValueError(f"The built-in US calendar covers {US_YEARS[0]} to {US_YEARS[-1]} only")
    return build_calendar(
        market,
        start,
        end,
        closed=frozenset(map(date.fromisoformat, _US_CLOSED.split())),
        half=frozenset(map(date.fromisoformat, _US_EARLY.split())),
        opens=time(9, 30),
        closes=time(16),
        half_closes=time(13),
        provenance_id=provenance_id,
    )
