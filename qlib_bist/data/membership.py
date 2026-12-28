"""Point-in-time index membership and disclosure of survivorship bias.

Testing a strategy on today's index members favours companies that did well
enough to still be there. ``describe_universe`` decides whether a result may be
called unbiased, and ``UniverseDisclosure.label`` must accompany every reported
performance figure.
"""

from dataclasses import dataclass
from datetime import date
from typing import FrozenSet, Tuple

from .quality import check_quality, connect
from .schemas import MarketData


class SurvivorshipBiasError(ValueError):
    """A result was about to be presented as unbiased without the evidence for it."""


def members_on(data: MarketData, index_code: str, day: date) -> FrozenSet[str]:
    """Return the instruments in the index on ``day``."""
    with connect(data.tables()) as database:
        rows = database.execute(
            """SELECT instrument_id FROM index_membership
            WHERE index_code = ? AND valid_from <= ? AND (valid_to IS NULL OR ? < valid_to)""",
            [index_code, day, day],
        ).fetchall()
    return frozenset(row[0] for row in rows)


@dataclass(frozen=True)
class UniverseDisclosure:
    """Whether a back-test universe is free of survivorship bias, and if not, why."""

    index_code: str
    start: date
    end: date
    is_synthetic: bool
    problems: Tuple[str, ...]

    @property
    def label(self) -> str:
        """Text to show next to any performance figure."""
        period = f"{self.index_code}, {self.start} to {self.end}"
        if self.is_synthetic:
            return f"SYNTHETIC DATA, not market performance ({period})"
        if self.problems:
            return f"BIASED UNIVERSE, not historical performance ({period}): " + "; ".join(self.problems)
        return f"Point-in-time universe ({period})"

    def require_unbiased(self) -> None:
        """Raise unless the result may be presented as unbiased historical performance."""
        if self.is_synthetic or self.problems:
            raise SurvivorshipBiasError(self.label)


def describe_universe(
    data: MarketData, index_code: str, start: date, end: date, *, expected_size: int
) -> UniverseDisclosure:
    """Check that membership is complete for every session of the period and that no member lacks prices entirely.

    Single missing prices are left to the ``missing_observation`` warning, because they can be halts.
    """
    if end < start:
        raise ValueError("end is before start")
    problems = []
    report = check_quality(data, index_sizes={index_code: expected_size}).to_pylist()
    wrong_sizes = {
        row["date"] for row in report if row["check"] == "unexpected_member_count" and start <= row["date"] <= end
    }
    if wrong_sizes:
        problems.append(f"membership is incomplete on {len(wrong_sizes)} sessions")
    others = sum(row["severity"] == "error" and row["check"] != "unexpected_member_count" for row in report)
    if others:
        problems.append(f"the data has {others} quality errors")
    with connect(data.tables()) as database:
        days, sessions = database.execute(
            """SELECT count(*), count(*) FILTER (session_type <> 'closed')
            FROM trading_calendar WHERE date BETWEEN ? AND ?""",
            [start, end],
        ).fetchone()
        unpriced = database.execute(
            """SELECT count(DISTINCT m.instrument_id) FROM index_membership m
            WHERE m.index_code = ? AND m.valid_from <= ? AND (m.valid_to IS NULL OR m.valid_to > ?)
              AND EXISTS (SELECT 1 FROM trading_calendar c WHERE c.session_type <> 'closed'
                          AND c.date BETWEEN greatest(m.valid_from, ?::DATE) AND ?
                          AND (m.valid_to IS NULL OR c.date < m.valid_to))
              AND NOT EXISTS (SELECT 1 FROM daily_prices p WHERE p.instrument_id = m.instrument_id
                              AND p.date BETWEEN greatest(m.valid_from, ?::DATE) AND ?
                              AND (m.valid_to IS NULL OR p.date < m.valid_to))""",
            [index_code, end, start, start, end, start, end],
        ).fetchone()[0]
    if days != (end - start).days + 1 or not sessions:
        problems.append("the trading calendar does not cover the period")
    if unpriced:
        problems.append(f"{unpriced} members have no prices while in the index")
    return UniverseDisclosure(index_code, start, end, data.is_synthetic, tuple(problems))
