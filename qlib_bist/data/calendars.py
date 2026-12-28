"""Trading calendars built from official holiday lists.

US dates from 2024 come from official publications. Earlier ones follow the
published holiday rules plus the exceptional closures; every session from 2008 to
2026 was compared with the days on which SPY traded. Asking for a period outside
them is an error, never a guess. For Borsa Istanbul no list is included yet, so
its calendar has to be imported.
"""

from datetime import date, datetime, time, timedelta, timezone
from typing import AbstractSet, Any, Dict, List, Set, Tuple
from zoneinfo import ZoneInfo

from dateutil.easter import easter
import pyarrow as pa

from qlib_bist.markets import MarketSpec

from .schemas import SCHEMAS

US_SOURCE = (
    "https://ir.theice.com/press/news-details/2023/NYSE-Group-Announces-2024-2025-and-2026-Holiday-and-Early-Closings-Calendar/default.aspx ; "
    "https://ir.theice.com/press/news-details/2025/NYSE-Group-Announces-2026-2027-and-2028-Holiday-and-Early-Closings-Calendar/default.aspx ; "
    "https://www.nasdaq.com/articles/stock-market-will-be-closed-january-9-2025"
)
US_YEARS = range(2008, 2028)
_US_LISTED_FROM = 2024
_US_CLOSED = """
2024-01-01 2024-01-15 2024-02-19 2024-03-29 2024-05-27 2024-06-19 2024-07-04 2024-09-02 2024-11-28 2024-12-25
2025-01-01 2025-01-09 2025-01-20 2025-02-17 2025-04-18 2025-05-26 2025-06-19 2025-07-04 2025-09-01 2025-11-27 2025-12-25
2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25 2026-06-19 2026-07-03 2026-09-07 2026-11-26 2026-12-25
2027-01-01 2027-01-18 2027-02-15 2027-03-26 2027-05-31 2027-06-18 2027-07-05 2027-09-06 2027-11-25 2027-12-24
"""
_US_EARLY = """
2024-07-03 2024-11-29 2024-12-24 2025-07-03 2025-11-28 2025-12-24 2026-11-27 2026-12-24 2027-11-26
"""


# Hurricane Sandy, and the day of mourning for President George H. W. Bush.
_US_EXCEPTIONAL = {date(2012, 10, 29), date(2012, 10, 30), date(2018, 12, 5)}


def _weekday(year: int, month: int, weekday: int, number: int) -> date:
    """Return the ``number``-th given weekday of a month; -1 is the last one."""
    if number < 0:
        last = (date(year, month, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        return last - timedelta(days=(last.weekday() - weekday) % 7)
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (number - 1))


def _us_rules(year: int) -> Tuple[Set[date], Set[date]]:
    """Return the closed and early-closing days that the NYSE holiday rules give for a year."""
    fixed = [date(year, 7, 4), date(year, 12, 25)] + ([date(year, 6, 19)] if year >= 2022 else [])
    # Saturday holidays move to Friday and Sunday holidays to Monday, except that New Year never moves to December.
    closed = {day + timedelta(days={5: -1, 6: 1}.get(day.weekday(), 0)) for day in fixed}
    new_year = date(year, 1, 1)
    closed.add(new_year + timedelta(days=1) if new_year.weekday() == 6 else new_year)
    thanksgiving = _weekday(year, 11, 3, 4)
    closed |= {
        _weekday(year, 1, 0, 3),
        _weekday(year, 2, 0, 3),
        easter(year) - timedelta(days=2),
        _weekday(year, 5, 0, -1),
        _weekday(year, 9, 0, 1),
        thanksgiving,
    }
    closed |= {day for day in _US_EXCEPTIONAL if day.year == year}
    half = {date(year, 7, 3), thanksgiving + timedelta(days=1), date(year, 12, 24)}
    if date(year, 7, 4).weekday() >= 5:
        half.discard(date(year, 7, 3))
    return closed, {day for day in half - closed if day.weekday() < 5}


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
    """Return the NYSE and Nasdaq calendar for a period inside ``US_YEARS``."""
    if not set(market.exchanges) <= {"XNAS", "XNYS", "ARCX"}:
        raise ValueError(f"No built-in calendar for {market.code}")
    if end < start or start.year not in US_YEARS or end.year not in US_YEARS:
        raise ValueError(f"The built-in US calendar covers {US_YEARS[0]} to {US_YEARS[-1]} only")
    closed = set(map(date.fromisoformat, _US_CLOSED.split()))
    half = set(map(date.fromisoformat, _US_EARLY.split()))
    for year in range(start.year, min(end.year + 1, _US_LISTED_FROM)):
        holidays, early = _us_rules(year)
        closed |= holidays
        half |= early
    return build_calendar(
        market,
        start,
        end,
        closed=closed,
        half=half,
        opens=time(9, 30),
        closes=time(16),
        half_closes=time(13),
        provenance_id=provenance_id,
    )
