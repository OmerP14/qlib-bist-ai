"""Status of models, and what it takes to call one validated.

The thresholds were set on 2026-12-28, before any model was measured against them.
They are research conventions, not guarantees of future results. Changing them
after seeing a result would defeat their purpose.
"""

import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from scipy.stats import norm


class Status(str, Enum):
    """Only ``VALIDATED`` may be presented as more than an experiment."""

    EXPERIMENTAL = "EXPERIMENTAL"  # being developed; no out-of-sample result
    UNVALIDATED = "UNVALIDATED"  # tested, but the requirements are not met
    VALIDATED = "VALIDATED"
    SUSPENDED = "SUSPENDED"  # stopped because of drift, data problems or an error
    RETIRED = "RETIRED"


_ALLOWED = {
    None: {Status.EXPERIMENTAL, Status.UNVALIDATED},
    Status.EXPERIMENTAL: {Status.UNVALIDATED, Status.SUSPENDED, Status.RETIRED},
    Status.UNVALIDATED: {Status.VALIDATED, Status.SUSPENDED, Status.RETIRED},
    Status.VALIDATED: {Status.UNVALIDATED, Status.SUSPENDED, Status.RETIRED},
    Status.SUSPENDED: {Status.UNVALIDATED, Status.RETIRED},  # never straight back to validated
    Status.RETIRED: set(),
}

# Periods whose results have been seen, by market. They can never again be an untouched test.
INSPECTED: Mapping[str, Tuple[Tuple[date, date], ...]] = {"US": ((date(2021, 1, 1), date(2026, 12, 28)),)}


def is_exploratory(market: str, start: date, end: date) -> bool:
    """Return whether the period overlaps one whose results were already seen."""
    return any(start <= last and first <= end for first, last in INSPECTED.get(market, ()))


@dataclass(frozen=True)
class Requirements:
    """Minimum evidence for ``VALIDATED``."""

    holdout_sessions: int = 252
    significance: float = 0.05  # one-sided, after correction for the number of trials
    stable_share: float = 0.6  # of the years or quarters with a positive rank IC
    max_drift: float = 0.25  # largest population stability index of the inputs
    forward_sessions: int = 126  # paper trading after the model was fixed


@dataclass(frozen=True)
class Evidence:
    """Measured results. ``None`` means not measured, which never counts as met."""

    unbiased_real_data: Optional[bool] = None  # point-in-time universe without data errors, not synthetic
    holdout_sessions: Optional[int] = None
    holdout_untouched: Optional[bool] = None
    rank_ic_t: Optional[float] = None  # allowing for overlapping labels
    trials: Optional[int] = None  # every configuration tried on this question, also discarded ones
    excess_low: Optional[float] = None  # lower end of the 95% interval of the yearly excess over the benchmark
    includes_costs: Optional[bool] = None
    sharpe: Optional[float] = None
    benchmark_sharpe: Optional[float] = None
    positive_period_share: Optional[float] = None
    drift: Optional[float] = None
    forward_sessions: Optional[int] = None
    forward_excess: Optional[float] = None


@dataclass(frozen=True)
class Check:
    requirement: str
    met: bool
    detail: str


@dataclass(frozen=True)
class EligibilityReport:
    model_version: str
    checks: Tuple[Check, ...]

    @property
    def eligible(self) -> bool:
        return all(check.met for check in self.checks)

    @property
    def missing(self) -> List[str]:
        return [check.requirement for check in self.checks if not check.met]


def corrected_p_value(t: float, trials: int) -> float:
    """Return the one-sided p-value of the best of ``trials`` attempts (Bonferroni)."""
    return min(1.0, float(norm.sf(t)) * trials)


def assess(model_version: str, evidence: Evidence, requirements: Requirements = Requirements()) -> EligibilityReport:
    """Compare the evidence with every requirement."""
    e, r = evidence, requirements

    def known(*values: Any) -> bool:
        return all(v is not None and not (isinstance(v, float) and not math.isfinite(v)) for v in values)

    p = corrected_p_value(e.rank_ic_t, e.trials) if known(e.rank_ic_t, e.trials) and e.trials > 0 else None
    checks = [
        ("data quality", e.unbiased_real_data is True, f"unbiased real data: {e.unbiased_real_data}"),
        (
            "out-of-sample performance",
            known(e.holdout_sessions, e.rank_ic_t)
            and e.holdout_untouched is True
            and e.holdout_sessions >= r.holdout_sessions
            and e.rank_ic_t > 0,
            f"{e.holdout_sessions} sessions, untouched: {e.holdout_untouched}, rank IC t: {e.rank_ic_t}",
        ),
        (
            "statistical uncertainty",
            known(e.rank_ic_t) and norm.sf(e.rank_ic_t) <= r.significance,
            f"rank IC t: {e.rank_ic_t}",
        ),
        ("multiple testing", p is not None and p <= r.significance, f"corrected p-value: {p}, trials: {e.trials}"),
        (
            "benchmark-relative performance",
            known(e.excess_low) and e.excess_low > 0,
            f"lower end of the yearly excess return: {e.excess_low}",
        ),
        ("transaction costs", e.includes_costs is True, f"included: {e.includes_costs}"),
        (
            "risk-adjusted returns",
            known(e.sharpe, e.benchmark_sharpe) and e.sharpe > max(0.0, e.benchmark_sharpe),
            f"Sharpe {e.sharpe} against {e.benchmark_sharpe}",
        ),
        (
            "model stability",
            known(e.positive_period_share) and e.positive_period_share >= r.stable_share,
            f"share of periods with a positive rank IC: {e.positive_period_share}",
        ),
        ("drift", known(e.drift) and 0 <= e.drift <= r.max_drift, f"largest stability index: {e.drift}"),
        (
            "forward paper trading",
            known(e.forward_sessions, e.forward_excess)
            and e.forward_sessions >= r.forward_sessions
            and e.forward_excess > 0,
            f"{e.forward_sessions} sessions, excess return: {e.forward_excess}",
        ),
    ]
    return EligibilityReport(model_version, tuple(Check(name, bool(met), detail) for name, met, detail in checks))


def population_stability(reference: Sequence[float], recent: Sequence[float], bins: int = 10) -> float:
    """Return how far a distribution has moved. Above 0.25 is commonly read as a clear shift."""
    old, new = (np.asarray(values, dtype="float64") for values in (reference, recent))
    old, new = old[np.isfinite(old)], new[np.isfinite(new)]
    if len(old) < bins or not len(new):
        raise ValueError("Too few values to compare")
    edges = np.unique(np.quantile(old, np.linspace(0, 1, bins + 1)[1:-1]))
    shares = [
        np.bincount(np.searchsorted(edges, v, side="left"), minlength=len(edges) + 1) / len(v) for v in (old, new)
    ]
    before, after = (np.maximum(share, 1e-4) for share in shares)
    return float(((after - before) * np.log(after / before)).sum())


class ModelRegistry:
    """Append-only history of statuses in a JSON Lines file. A model that is not listed is UNVALIDATED."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def history(self, model_version: str) -> List[Dict[str, Any]]:
        if not self.path.is_file():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return [entry for entry in map(json.loads, lines) if entry["model_version"] == model_version]

    def status(self, model_version: str) -> Status:
        history = self.history(model_version)
        return Status(history[-1]["status"]) if history else Status.UNVALIDATED

    def record(
        self, model_version: str, status: Status, reason: str, *, eligibility: Optional[EligibilityReport] = None
    ) -> None:
        """Add a status. ``VALIDATED`` needs a report for the same model in which every requirement is met."""
        if not re.fullmatch(r"[a-z_]{1,40}-[0-9a-f]{12}", model_version) or not reason.strip():
            raise ValueError("A model version and a reason are required")
        history = self.history(model_version)
        current = Status(history[-1]["status"]) if history else None
        if status not in _ALLOWED[current]:
            raise ValueError(f"{model_version}: {current.value if current else 'new'} cannot become {status.value}")
        if status is Status.VALIDATED:
            if eligibility is None or eligibility.model_version != model_version:
                raise ValueError("VALIDATED needs an eligibility report for this model")
            if not eligibility.eligible:
                raise ValueError(f"{model_version} does not meet: {', '.join(eligibility.missing)}")
        entry = {
            "model_version": model_version,
            "status": status.value,
            "reason": reason,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "checks": [vars(check) for check in eligibility.checks] if eligibility else [],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(entry) + "\n")
