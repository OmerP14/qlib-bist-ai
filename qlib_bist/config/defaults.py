"""Defaults of the application: Borsa Istanbul first, US markets second."""

from dataclasses import dataclass
from typing import Mapping, Optional


@dataclass(frozen=True)
class MarketDefaults:
    """What a new paper portfolio in one market starts with."""

    market: str  # code in ``qlib_bist.markets``
    universe: Optional[str]  # index whose historical members form the universe; None: the shares of the snapshot
    universe_size: Optional[int]
    currency: str
    capital: float


PRIMARY_MARKET = "BIST"
SECONDARY_MARKET = "US"
LANGUAGE = "tr"  # of everything the application shows; code and technical documentation stay English
RISK_PROFILE = "balanced"

MARKET_DEFAULTS: Mapping[str, MarketDefaults] = {
    PRIMARY_MARKET: MarketDefaults("BIST", universe="XU100", universe_size=100, currency="TRY", capital=100_000),
    SECONDARY_MARKET: MarketDefaults("US", universe=None, universe_size=None, currency="USD", capital=10_000),
}
