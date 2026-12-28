"""Research signals in one standard form.

Signals are research output. Nothing in this repository sends orders, and nothing
here is investment advice. There is no confidence figure: the models are not
calibrated, and ``evidence`` says what the test period showed instead.
"""

from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Dict, List, Mapping

import pandas as pd

from .governance import Status
from .regressors import FittedModel

CLASSES = ("BUY", "HOLD", "SELL")
DISCLAIMER = "Research output, not investment advice. Do not use it for real orders."
_MAX_MISSING = 0.1  # share of empty inputs above which a row is not classified
_MAX_AGE = 5  # days between the prices and the time of the signal


@dataclass(frozen=True)
class Signal:
    """One prediction for one share."""

    symbol: str
    market: str
    timestamp: str  # session after whose close the signal was made
    horizon: int  # sessions, counted from the open of the next session
    predicted_return: float  # in excess of the average share of the universe
    rank: int  # 1 is the highest prediction
    universe_size: int
    classification: str  # BUY, HOLD or SELL, for research
    explanation: str  # inputs with the largest effect on this prediction
    data_quality: str  # "ok" or the problems found
    model_version: str
    model_status: str  # see ``governance.Status``; anything but VALIDATED is an experiment
    evidence: str  # result of the untouched test period
    disclaimer: str = DISCLAIMER


def make_signals(
    model: FittedModel,
    rows: pd.DataFrame,
    *,
    market: str,
    horizon: int,
    evidence: str,
    top: int,
    today: date,
    findings: Mapping[str, str],
    status: Status = Status.UNVALIDATED,
) -> List[Signal]:
    """Classify the shares in ``rows``, which holds the inputs of one session.

    The ``top`` highest predictions are BUY if positive, the ``top`` lowest are
    SELL if negative. A share with a data problem is always HOLD. ``findings``
    maps instruments to problems from the quality report.
    """
    days = rows.index.get_level_values("datetime").unique()
    if len(days) != 1:
        raise ValueError("Signals need the inputs of exactly one session")
    if days[0] <= model.trained_until:
        raise ValueError("The model was trained on labels from this session or later")
    if status in (Status.SUSPENDED, Status.RETIRED):
        raise ValueError(f"{model.version} is {status.value} and must not produce signals")
    if 2 * top > len(rows):
        raise ValueError("The universe is too small for this number of signals")
    predictions = model.predict(rows).droplevel("datetime")
    ranks = predictions.sort_index().rank(ascending=False, method="first").astype(int)
    missing = rows[model.inputs].isna().mean(axis=1).droplevel("datetime")
    explanations = model.explain(rows).droplevel("datetime")
    age = (today - days[0].date()).days
    signals = []
    for symbol in ranks.sort_values().index:
        problems = [findings[symbol]] if symbol in findings else []
        if missing[symbol] > _MAX_MISSING:
            problems.append(f"{missing[symbol]:.0%} of the inputs are missing")
        if age > _MAX_AGE:
            problems.append(f"prices are {age} days old")
        value, rank = float(predictions[symbol]), int(ranks[symbol])
        kind = "HOLD"
        if not problems and rank <= top and value > 0:
            kind = "BUY"
        elif not problems and rank > len(rows) - top and value < 0:
            kind = "SELL"
        signals.append(
            Signal(
                symbol=symbol,
                market=market,
                timestamp=str(days[0].date()),
                horizon=horizon,
                predicted_return=value,
                rank=rank,
                universe_size=len(rows),
                classification=kind,
                explanation=explanations[symbol],
                data_quality="; ".join(problems) or "ok",
                model_version=model.version,
                model_status=status.value,
                evidence=evidence,
            )
        )
    return signals


def as_records(signals: List[Signal]) -> List[Dict[str, Any]]:
    """Return plain dictionaries, for example for JSON."""
    return [asdict(signal) for signal in signals]
