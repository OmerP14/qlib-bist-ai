"""Simulated fill of one approved order at the opening price of its session.

The rules are the ones of ``qlib_bist.backtesting.simulate``: unfavourable slippage,
price steps, daily price limits and whole shares. There is no fill without an opening
price and volume, and never at a price from another moment of the day.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping

import numpy as np

from qlib_bist.backtesting import MarketHistory
from qlib_bist.backtesting.simulator import round_price

_EPSILON = 1e-9


@dataclass(frozen=True)
class Fill:
    """Negative ``shares`` are a sale. Without a fill, ``shares`` is 0 and ``note`` says why."""

    shares: float
    price: float
    commission: float
    slippage: float
    note: str = ""

    @property
    def cash(self) -> float:
        """Change of cash, after commission."""
        return -self.shares * self.price - self.commission


def _nothing(note: str) -> Fill:
    return Fill(0.0, 0.0, 0.0, 0.0, note)


def fill_order(
    history: MarketHistory,
    session: date,
    instrument: str,
    shares: float,
    *,
    held: float,
    settled_cash: float,
    costs: Mapping[str, Any],
) -> Fill:
    """Fill ``shares`` at the open of ``session`` as far as cash and holdings allow."""
    if instrument not in history.open.columns or session not in history.open.index:
        return _nothing("Seans için fiyat yok; emir gerçekleşmedi.")
    opening = float(history.open.at[session, instrument])
    volume = float(history.volume.at[session, instrument])
    if not np.isfinite(opening) or not opening > 0 or not volume > 0:
        return _nothing("Hisse o seans işlem görmedi; emir gerçekleşmedi.")
    market, buying = history.market, shares > 0
    sign = 1 if buying else -1
    price = float(round_price(market, np.array([opening * (1 + sign * costs["slippage"])]), up=buying)[0])
    if history.limit is not None:
        position = history.close.index.get_loc(session)
        ratio = history.share_ratio[instrument]
        before = (history.close[instrument] * ratio.cumprod()).iloc[:position].dropna()
        allowed = float(history.limit.at[session, instrument])
        if len(before) and np.isfinite(allowed):
            previous = float(before.iloc[-1] / ratio.cumprod().iloc[position - 1])
            reference = (previous - history.cash.at[session, instrument]) / ratio.iloc[position]
            highest, lowest = (
                float(round_price(market, np.array([reference * (1 + s * allowed)]), up=s < 0)[0]) for s in (1, -1)
            )
            # At the limit there is usually nobody on the other side.
            if buying and opening >= highest - _EPSILON:
                return _nothing("Hisse tavandan açıldı; alım gerçekleşmedi.")
            if not buying and opening <= lowest + _EPSILON:
                return _nothing("Hisse tabandan açıldı; satış gerçekleşmedi.")
            price = min(price, highest) if buying else max(price, lowest)
    wanted, note, lot = abs(shares), "", market.lot_size
    if buying:
        affordable = np.floor(settled_cash / (price * (1 + costs["commission"])) / lot + _EPSILON) * lot
        if affordable < wanted:
            wanted, note = float(affordable), "Açılış fiyatında nakit yetmediği için emir küçüldü."
    elif held < wanted:
        wanted, note = held, "Eldeki miktar kadar satıldı."
    if wanted <= 0:
        return _nothing("Açılış fiyatında nakit bir adet almaya yetmedi." if buying else "Satılacak hisse yok.")
    return Fill(sign * wanted, price, wanted * price * costs["commission"], wanted * abs(price - opening), note)
