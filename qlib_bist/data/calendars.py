"""Trading calendars built from official holiday lists.

US dates from 2024 come from official publications. Earlier ones follow the
published holiday rules plus the exceptional closures; every session from 2008 to
2026 was compared with the days on which SPY traded. Asking for a period outside
them is an error, never a guess.

Borsa Istanbul dates from 2018 to 2027 are the exchange's yearly holiday tables
for the equity market, plus the closure after the earthquakes of February 2023.
The tables are published before each year and have not been compared with traded
days, because there is no permitted price source yet. Session times are nominal.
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


BIST_SOURCE = "https://borsaistanbul.com/resmi-tatil-gunleri (equity market tables 2018 to 2027, read on 2026-12-28)"
BIST_YEARS = range(2018, 2028)
_BIST_CLOSED = """
2018-01-01 2018-04-23 2018-05-01 2018-06-15 2018-08-21 2018-08-22 2018-08-23 2018-08-24 2018-08-30 2018-10-29
2019-01-01 2019-04-23 2019-05-01 2019-06-04 2019-06-05 2019-06-06 2019-07-15 2019-08-12 2019-08-13 2019-08-14 2019-08-30
2019-10-29
2020-01-01 2020-04-23 2020-05-01 2020-05-19 2020-05-25 2020-05-26 2020-07-15 2020-07-31 2020-08-03 2020-10-29
2021-01-01 2021-04-23 2021-05-13 2021-05-14 2021-05-19 2021-07-15 2021-07-20 2021-07-21 2021-07-22 2021-07-23 2021-08-30
2021-10-29
2022-05-02 2022-05-03 2022-05-04 2022-05-19 2022-07-11 2022-07-12 2022-07-15 2022-08-30
2023-04-21 2023-05-01 2023-05-19 2023-06-28 2023-06-29 2023-06-30 2023-08-30
2024-01-01 2024-04-10 2024-04-11 2024-04-12 2024-04-23 2024-05-01 2024-06-17 2024-06-18 2024-06-19 2024-07-15 2024-08-30
2024-10-29
2025-01-01 2025-03-31 2025-04-01 2025-04-23 2025-05-01 2025-05-19 2025-06-06 2025-06-09 2025-07-15 2025-10-29
2026-01-01 2026-03-20 2026-04-23 2026-05-01 2026-05-19 2026-05-27 2026-05-28 2026-05-29 2026-07-15 2026-10-29
2027-01-01 2027-03-09 2027-03-10 2027-03-11 2027-04-23 2027-05-17 2027-05-18 2027-05-19 2027-07-15 2027-08-30 2027-10-29
"""
# Trades of 8 February 2023 were cancelled and the market reopened on the 15th. From press reports, for example
# https://medyascope.tv/2023/02/08/borsa-istanbulda-islemler-durduruldu/
_BIST_EXCEPTIONAL = "2023-02-08 2023-02-09 2023-02-10 2023-02-13 2023-02-14"
_BIST_HALF = """
2018-06-14 2018-08-20 2019-06-03 2019-10-28 2020-07-30 2020-10-28 2021-05-12 2021-07-19 2021-10-28 2022-07-08 2022-10-28
2023-04-20 2023-06-27 2024-04-09 2024-10-28 2025-06-05 2025-10-28 2026-03-19 2026-05-26 2026-10-28 2027-03-08 2027-10-28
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


def bist_calendar(market: MarketSpec, start: date, end: date, *, provenance_id: str) -> pa.Table:
    """Return the calendar of the Borsa Istanbul equity market for a period inside ``BIST_YEARS``."""
    if market.exchanges != ("XIST",):
        raise ValueError(f"No built-in calendar for {market.code}")
    if end < start or start.year not in BIST_YEARS or end.year not in BIST_YEARS:
        raise ValueError(f"The built-in BIST calendar covers {BIST_YEARS[0]} to {BIST_YEARS[-1]} only")
    return build_calendar(
        market,
        start,
        end,
        closed=set(map(date.fromisoformat, f"{_BIST_CLOSED} {_BIST_EXCEPTIONAL}".split())),
        half=set(map(date.fromisoformat, _BIST_HALF.split())),
        opens=time(10),
        closes=time(18),
        half_closes=time(12, 30),
        provenance_id=provenance_id,
    )


def builtin_calendar(market: MarketSpec, start: date, end: date, *, provenance_id: str) -> Tuple[pa.Table, str]:
    """Return the built-in calendar of ``market`` and where it comes from."""
    if "XIST" in market.exchanges:
        return bist_calendar(market, start, end, provenance_id=provenance_id), BIST_SOURCE
    return us_calendar(market, start, end, provenance_id=provenance_id), US_SOURCE
