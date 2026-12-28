"""Runs an imported model on this computer with invented prices, to see that it works here.

The prices are random walks, so the ranking means nothing. Nothing is saved, and no
portfolio uses the result.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Dict, Tuple

import numpy as np

from qlib_bist.config.paths import RuntimePaths
from qlib_bist.data.synthetic import synthetic_market

from .governance import ModelRegistry
from .panel import RELATIVE, SLOW, compact_panel
from .signals import Signal, make_signals

SEED = 20261  # not the seed of the notebooks, so that the model meets prices it has never seen
EVIDENCE = "SYNTHETIC prices without any signal. This is no evidence of skill"
_SHARES, _TOP, _HISTORY = 40, 10, timedelta(days=560)


@dataclass(frozen=True)
class Trial:
    """The result of one trial, for people to look at."""

    description: Dict[str, Any]  # what the model file says about itself, and its status here
    session: date
    inputs: int
    signals: Tuple[Signal, ...]


def try_model(version: str, paths: RuntimePaths) -> Trial:
    """Load an imported model with its recorded digest and rank invented shares after its training period."""
    from .__main__ import load_imported  # the command line also uses this module

    known = [*SLOW, *(f"RANK_{name}" for name in SLOW), *(f"RELATIVE_{name}" for name in RELATIVE)]
    model, about = load_imported(version, paths, known_inputs=known)
    if about["market"] != "BIST":
        raise ValueError(f"{version} was trained for {about['market']}; invented prices exist for BIST only")
    end = max(date(2026, 6, 30), model.trained_until.date() + timedelta(days=30))
    data = synthetic_market(_SHARES, start=end - _HISTORY, end=end, seed=SEED)
    panel = compact_panel(data, (about["horizon"],))
    days = panel.index.get_level_values("datetime")
    rows = panel[days == days.max()]
    first, again = model.predict(rows), model.predict(rows)
    if not np.isfinite(first).all() or not first.equals(again):
        raise ValueError(f"{version} gives predictions that are not finite or not repeatable")
    registry = ModelRegistry(paths.models / "registry.jsonl")
    signals = make_signals(
        model,
        rows,
        market="BIST",
        horizon=about["horizon"],
        evidence=EVIDENCE,
        top=_TOP,
        today=days.max().date(),
        findings={},
        status=registry.status(version),
    )
    description = {"model_version": version, "status": registry.status(version).value, **about}
    return Trial(description, days.max().date(), len(model.inputs), tuple(signals))
