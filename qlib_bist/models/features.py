"""Model inputs and labels from Qlib data.

Inputs are Qlib's Alpha158 set, some slower measures that its 60-day window
cannot express, and comparisons with the other shares on the same day. Every
input for a day uses closes up to that day. Labels use later prices and have names
starting with ``label_``, so they cannot be mistaken for inputs.
"""

from typing import List, Sequence, Tuple

import numpy as np
import pandas as pd
from qlib.contrib.data.loader import Alpha158DL
from qlib.data import D

from .panel import HISTORY, SLOW, cross_sectional, label_name

# Alpha158 without VWAP0: our US data has no traded value, so no average price.
_ALPHA158 = {"kbar": {}, "price": {"windows": [0], "feature": ["OPEN", "HIGH", "LOW"]}, "rolling": {}}


def feature_config() -> Tuple[List[str], List[str]]:
    """Return the Qlib expressions and names of the inputs that need one share only."""
    fields, names = Alpha158DL.get_feature_config(_ALPHA158)
    return [*fields, *SLOW.values()], [*names, *SLOW]


def build_panel(instruments: Sequence[str], horizons: Sequence[int]) -> pd.DataFrame:
    """Return inputs and labels indexed by (datetime, instrument).

    The label for a day is the return from the open of the next session, when the
    decision can first be traded, to the open ``horizon`` sessions later. It is
    empty where that lies beyond the data. Missing values stay empty.
    """
    fields, names = feature_config()
    labels = [f"Ref($open, -{h + 1})/Ref($open, -1)-1" for h in horizons]
    panel = D.features(list(instruments), [*fields, *labels, f"Ref($close, {HISTORY})", "$close"])
    panel.columns = [*names, *map(label_name, horizons), "_first", "_close"]
    panel = panel.swaplevel().sort_index()
    # Qlib computes rolling values from whatever exists, so short histories are removed explicitly.
    panel = panel[panel["_first"].notna() & panel["_close"].notna()].drop(columns=["_first", "_close"])
    panel = panel.replace([np.inf, -np.inf], np.nan)
    return pd.concat([panel, cross_sectional(panel)], axis=1).astype("float32")
