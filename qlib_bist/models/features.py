"""Model inputs and labels from Qlib data.

Inputs are Qlib's Alpha158 set, some slower measures that its 60-day window
cannot express, and comparisons with the other shares on the same day. Every
input for a day uses closes up to that day. Labels use later prices and have names
starting with ``label_``, so they cannot be mistaken for inputs.
"""

from typing import Dict, List, Sequence, Tuple

import numpy as np
import pandas as pd
from qlib.contrib.data.loader import Alpha158DL
from qlib.data import D

HISTORY = 252  # sessions a share must have traded before it is used

# Alpha158 without VWAP0: our US data has no traded value, so no average price.
_ALPHA158 = {"kbar": {}, "price": {"windows": [0], "feature": ["OPEN", "HIGH", "LOW"]}, "rolling": {}}

_SLOW: Dict[str, str] = {
    "MOM_12_1": f"Ref($close, 21)/Ref($close, {HISTORY})-1",
    "MOM_6_1": "Ref($close, 21)/Ref($close, 126)-1",
    "RET_5": "$close/Ref($close, 5)-1",
    "RET_20": "$close/Ref($close, 20)-1",
    "RET_60": "$close/Ref($close, 60)-1",
    "RET_120": "$close/Ref($close, 120)-1",
    "TREND_200": "$close/Mean($close, 200)-1",
    "HIGH_252": f"$close/Max($high, {HISTORY})-1",
    "VOLATILITY_20": "Std($close/Ref($close, 1)-1, 20)",
    "VOLATILITY_120": "Std($close/Ref($close, 1)-1, 120)",
    "VOLUME_TREND": "Mean($volume, 5)/(Mean($volume, 60)+1e-12)",
    "TRADED_VALUE": "Log(Mean($close*$volume, 20)+1)",
}
_RELATIVE = ("RET_5", "RET_20", "RET_60", "RET_120")  # return minus the median of all shares that day


def feature_config() -> Tuple[List[str], List[str]]:
    """Return the Qlib expressions and names of the inputs that need one share only."""
    fields, names = Alpha158DL.get_feature_config(_ALPHA158)
    return [*fields, *_SLOW.values()], [*names, *_SLOW]


def label_name(horizon: int) -> str:
    return f"label_{horizon}"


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


def cross_sectional(panel: pd.DataFrame) -> pd.DataFrame:
    """Compare every share with the others on the same day. No other day is involved, so nothing is fitted."""
    days = panel[list(_SLOW)].groupby(level="datetime")
    ranks = (days.rank(pct=True) - 0.5).add_prefix("RANK_")
    relative = panel[list(_RELATIVE)] - days[list(_RELATIVE)].transform("median")
    return pd.concat([ranks, relative.add_prefix("RELATIVE_")], axis=1)


def input_names(panel: pd.DataFrame) -> List[str]:
    return [name for name in panel.columns if not name.startswith("label_")]
