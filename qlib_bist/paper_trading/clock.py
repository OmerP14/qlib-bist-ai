"""Sessions of a market in real time, from the built-in official calendars.

Local exchange times are converted with the time zone database, so daylight
saving time needs no special treatment. Outside the calendars there is an error,
never a guess.
"""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from qlib_bist.data.calendars import BIST_YEARS, US_YEARS, builtin_calendar
from qlib_bist.markets import MarketSpec

# Exchange time from which the prices of a session can be expected: (time, days after the session).
_READY: Dict[str, Tuple[time, int]] = {"BIST": (time(19, 30), 0), "US": (time(0, 30), 1)}


@dataclass(frozen=True)
class Session:
    day: date
    opens: datetime
    closes: datetime
    half: bool


class CalendarError(RuntimeError):
    """The official calendar does not cover the date."""


class MarketClock:
    """Answers what the market is doing at a given moment."""

    def __init__(self, market: MarketSpec) -> None:
        self.market = market
        self.zone = ZoneInfo(market.timezone)
        years = BIST_YEARS if "XIST" in market.exchanges else US_YEARS
        self._last_day = date(years[-1], 12, 31)
        table, _ = builtin_calendar(market, date(years[0], 1, 1), self._last_day, provenance_id="clock")
        self.sessions: List[Session] = [
            Session(row["date"], row["open_at"], row["close_at"], row["session_type"] == "half")
            for row in table.to_pylist()
            if row["session_type"] != "closed"
        ]
        self._days = [session.day for session in self.sessions]
        self._index = {day: number for number, day in enumerate(self._days)}

    def ready_at(self, session: date) -> datetime:
        """Return when the prices of a session can be expected."""
        clock, later = _READY[self.market.code]
        return datetime.combine(session + timedelta(days=later), clock, self.zone)

    def session(self, day: date) -> Session:
        try:
            return self.sessions[self._index[day]]
        except KeyError:
            raise CalendarError(f"{day} {self.market.code} takviminde bir işlem günü değil") from None

    def after(self, day: date, count: int = 1) -> date:
        """Return the ``count``-th session after a session."""
        self.session(day)
        position = self._index[day] + count
        if position >= len(self._days):
            raise CalendarError(f"{self.market.code} tatil takvimi {self._last_day} tarihinde bitiyor; güncellenmeli")
        return self._days[position]

    def between(self, first: date, last: date) -> int:
        """Return the number of sessions from ``first`` (excluded) to ``last`` (included)."""
        return bisect_right(self._days, last) - bisect_right(self._days, first)

    def latest_ready(self, now: datetime) -> date:
        """Return the last session whose prices can be expected at ``now``."""
        if now.tzinfo is None:
            raise ValueError("The moment needs a time zone")
        if now.astimezone(self.zone).date() > self._last_day:
            raise CalendarError(f"{self.market.code} tatil takvimi {self._last_day} tarihinde bitiyor; güncellenmeli")
        position = bisect_right(self._days, now.astimezone(self.zone).date()) - 1
        while position >= 0 and self.ready_at(self._days[position]) > now:
            position -= 1
        if position < 0:
            raise CalendarError(f"{self.market.code} takvimi bu tarihi kapsamıyor")
        return self._days[position]

    def ends_week(self, session: date) -> bool:
        """Return whether the next session is in another calendar week."""
        return self.after(session).isocalendar()[:2] != session.isocalendar()[:2]

    def ends_month(self, session: date) -> bool:
        """Return whether the next session is in another calendar month."""
        return self.after(session).month != session.month

    def status(self, now: datetime) -> str:
        """Describe the state of the market in Turkish."""
        today = now.astimezone(self.zone).date()
        current: Optional[Session] = self.sessions[self._index[today]] if today in self._index else None
        if current is None:
            return "kapalı (tatil veya hafta sonu)"
        kind = " (yarım gün)" if current.half else ""
        if now < current.opens:
            return f"henüz açılmadı{kind}"
        return f"{'açık' if now < current.closes else 'kapandı'}{kind}"
