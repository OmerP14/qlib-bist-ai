"""Chart indicators in their usual definitions. They are for looking only; no strategy uses them."""

import numpy as np
import pandas as pd

from qlib_bist.paper_trading.market import MarketContext

AVERAGES = (20, 50, 200)


def rsi(close: pd.DataFrame, window: int = 14) -> pd.DataFrame:
    """Wilder's relative strength index, from 0 to 100."""
    change = close.diff()

    def smooth(values: pd.DataFrame) -> pd.DataFrame:
        return values.ewm(alpha=1 / window, adjust=False, min_periods=window).mean()

    gain, loss = smooth(change.clip(lower=0)), smooth(-change.clip(upper=0))
    total = gain + loss
    return 100 * gain / total.where(total > 0)


def macd(close: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    """Return the columns ``macd``, ``signal`` and ``histogram`` for one share."""

    def smooth(values: pd.DataFrame, span: int) -> pd.DataFrame:
        return values.ewm(span=span, adjust=False, min_periods=span).mean()

    line = smooth(close, fast) - smooth(close, slow)
    average = smooth(line.dropna(), signal).reindex(line.index)
    return pd.DataFrame({"macd": line, "signal": average, "histogram": line - average})


def candles(context: MarketContext, symbol: str) -> pd.DataFrame:
    """Return the prices of one share in terms of its shares of today, with averages, RSI and MACD.

    Prices are adjusted for splits and bonus issues, not for dividends. Days without a price are left out.
    """
    table = context.recent.daily_prices.to_pandas(date_as_object=True)
    table = table[table["instrument_id"] == symbol].set_index("date").sort_index()
    factor = context.history.share_ratio[symbol].cumprod()
    factor = (factor / factor.iloc[-1]).reindex(table.index)
    prices = table[["open", "high", "low", "close"]].mul(factor, axis=0)
    prices["volume"] = table["volume"] / factor
    for window in AVERAGES:
        prices[f"average_{window}"] = prices["close"].rolling(window).mean()
    prices["rsi"] = rsi(prices["close"])
    return prices.join(macd(prices["close"])).replace([np.inf, -np.inf], np.nan)
