"""Target weights for ``qlib_bist.backtesting.simulate``. Every row uses information up to its own date only."""

from typing import Sequence

import pandas as pd

INVESTED = 0.95  # the rest covers costs and price changes until the trade


def schedule(sessions: Sequence, first: object, last: object, every: int, offset: int = 0) -> list:
    """Return every ``every``-th session from ``first`` on, the first one shifted by ``offset``.

    ``first`` itself always gets a decision, so that schedules with different offsets are invested equally early.
    """
    period = [day for day in sessions if first <= day <= last]
    return sorted({period[0], *period[offset::every]})


def top_weights(scores: pd.DataFrame, days: Sequence, top: int) -> pd.DataFrame:
    """Give equal weights to the ``top`` shares with the highest scores. Ties are resolved by name."""
    ranks = scores.loc[list(days)].sort_index(axis=1).rank(axis=1, ascending=False, method="first")
    return (ranks <= top) * (INVESTED / top)


def equal_weights(available: pd.DataFrame, days: Sequence, condition: pd.DataFrame = None) -> pd.DataFrame:
    """Divide the portfolio among all available shares; those that fail ``condition`` stay in cash."""
    known = available.loc[list(days)].notna()
    weights = known.div(known.sum(axis=1), axis=0) * INVESTED
    return weights if condition is None else weights.where(condition.loc[list(days)], 0.0)
