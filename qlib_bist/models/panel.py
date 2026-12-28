"""Model inputs that do not need Qlib, so that they can also be computed on Google Colab.

``compact_panel`` gives the same 28 slower measures, ranks and comparisons as
``features.build_panel``, which computes them with Qlib and adds Alpha158. A model
trained on these inputs in Colab can therefore be used on the local panel.
"""

from typing import Dict, List, Sequence

import numpy as np
import pandas as pd

from qlib_bist.data import MarketData
from qlib_bist.data.qlib_export import instrument_frame

HISTORY = 252  # sessions a share must have traded before it is used

# As Qlib expressions. ``_slow_measures`` computes the same with pandas.
SLOW: Dict[str, str] = {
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
RELATIVE = ("RET_5", "RET_20", "RET_60", "RET_120")  # return minus the median of all shares that day


def label_name(horizon: int) -> str:
    return f"label_{horizon}"


def input_names(panel: pd.DataFrame) -> List[str]:
    return [name for name in panel.columns if not name.startswith("label_")]


def cross_sectional(panel: pd.DataFrame) -> pd.DataFrame:
    """Compare every share with the others on the same day. No other day is involved, so nothing is fitted."""
    days = panel[list(SLOW)].groupby(level="datetime")
    ranks = (days.rank(pct=True) - 0.5).add_prefix("RANK_")
    relative = panel[list(RELATIVE)] - days[list(RELATIVE)].transform("median")
    return pd.concat([ranks, relative.add_prefix("RELATIVE_")], axis=1)


def _slow_measures(prices: pd.DataFrame) -> pd.DataFrame:
    close, volume = prices["close"], prices["volume"]
    daily = close / close.shift(1) - 1

    def mean(values: pd.Series, window: int) -> pd.Series:
        return values.rolling(window, min_periods=1).mean()

    result = {
        "MOM_12_1": close.shift(21) / close.shift(HISTORY) - 1,
        "MOM_6_1": close.shift(21) / close.shift(126) - 1,
        **{f"RET_{n}": close / close.shift(n) - 1 for n in (5, 20, 60, 120)},
        "TREND_200": close / mean(close, 200) - 1,
        "HIGH_252": close / prices["high"].rolling(HISTORY, min_periods=1).max() - 1,
        "VOLATILITY_20": daily.rolling(20, min_periods=1).std(),
        "VOLATILITY_120": daily.rolling(120, min_periods=1).std(),
        "VOLUME_TREND": mean(volume, 5) / (mean(volume, 60) + 1e-12),
        "TRADED_VALUE": np.log(mean(close * volume, 20) + 1),
    }
    return pd.DataFrame(result)[list(SLOW)]


def compact_panel(data: MarketData, horizons: Sequence[int], *, lags: int = 0) -> pd.DataFrame:
    """Return inputs and labels indexed by (datetime, instrument), like ``features.build_panel``.

    ``lags`` adds the last daily returns and relative volumes as separate inputs
    (``SEQ_RETURN_00`` is today), which sequence models need.
    """
    calendar = data.trading_calendar.to_pandas(date_as_object=True)
    sessions = pd.Index(sorted(calendar.loc[calendar["session_type"] != "closed", "date"]))
    listing = data.instruments.to_pandas()
    shares = set(listing.loc[listing["kind"] == "share", "instrument_id"])
    actions = data.corporate_actions.to_pandas(date_as_object=True)
    parts = {}
    for code, raw in data.daily_prices.to_pandas(date_as_object=True).groupby("instrument_id"):
        if code not in shares:
            continue
        prices = instrument_frame(raw, actions[actions["instrument_id"] == code], sessions)
        table = _slow_measures(prices)
        columns = {}
        for lag in range(lags):
            columns[f"SEQ_RETURN_{lag:02d}"] = prices["change"].shift(lag)
            columns[f"SEQ_VOLUME_{lag:02d}"] = np.log(
                (prices["volume"] + 1) / (prices["volume"].rolling(60, min_periods=1).mean() + 1)
            ).shift(lag)
        for horizon in horizons:
            # From the next open, when the decision can first be traded, to the open ``horizon`` sessions later.
            columns[label_name(horizon)] = prices["open"].shift(-horizon - 1) / prices["open"].shift(-1) - 1
        table = pd.concat([table, pd.DataFrame(columns, index=table.index)], axis=1)
        parts[code] = table[prices["close"].shift(HISTORY).notna() & prices["close"].notna()]
    panel = pd.concat(parts, names=["instrument", "datetime"]).swaplevel()
    panel.index = panel.index.set_levels(pd.to_datetime(panel.index.levels[0]), level=0)
    panel = panel.sort_index().replace([np.inf, -np.inf], np.nan)
    return pd.concat([panel, cross_sectional(panel)], axis=1).astype("float32")
