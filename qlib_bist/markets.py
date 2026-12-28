"""Market definitions: currency, time zone, trading rules and costs.

Everything that differs between Borsa Istanbul and the US exchanges is described
here, so the rest of the code never tests which market it is working with.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, Optional, Tuple


@dataclass(frozen=True)
class MarketSpec:
    """A group of exchanges that share a currency, a calendar and trading rules."""

    code: str
    exchanges: Tuple[str, ...]  # ISO 10383 market identifier codes
    currency: str  # ISO 4217
    timezone: str
    benchmark: str  # code of the index that results are compared with
    lot_size: int  # shares
    settlement_days: int  # trading days after the trade; not simulated yet
    # Segments with their own daily price limit. Empty if the market has no such limits.
    segments: Tuple[str, ...] = ()
    # Without price limits, a larger close-to-close move is reported for review.
    review_move: float = 0.25

    @property
    def has_price_limits(self) -> bool:
        return bool(self.segments)


_US: Dict[str, Any] = {"currency": "USD", "timezone": "America/New_York", "lot_size": 1, "settlement_days": 1}

_MARKETS = {
    spec.code: spec
    for spec in (
        MarketSpec(
            code="BIST",
            exchanges=("XIST",),
            currency="TRY",
            timezone="Europe/Istanbul",
            benchmark="XU100",
            lot_size=1,
            settlement_days=2,
            segments=("yildiz", "ana", "alt", "yip", "poip"),
        ),
        MarketSpec(code="NASDAQ", exchanges=("XNAS",), benchmark="IXIC", **_US),
        MarketSpec(code="NYSE", exchanges=("XNYS",), benchmark="NYA", **_US),
        # For universes that span both exchanges, such as the S&P 500.
        MarketSpec(code="US", exchanges=("XNAS", "XNYS"), benchmark="SPX", **_US),
    )
}


def get_market(code: str) -> MarketSpec:
    """Return a built-in or registered market."""
    try:
        return _MARKETS[code]
    except KeyError:
        raise ValueError(f"Unknown market {code!r}; known markets are {sorted(_MARKETS)}") from None


def register_market(spec: MarketSpec) -> None:
    """Add a market. An existing definition cannot be changed, because stored data refers to it by code."""
    if _MARKETS.setdefault(spec.code, spec) != spec:
        raise ValueError(f"Market {spec.code!r} is already defined differently")


@dataclass(frozen=True)
class TransactionCosts:
    """Costs as fractions of the traded value.

    There are no defaults on purpose. Commissions depend on the broker and levies
    change, so every back-test has to state what it assumes and where that is from.
    """

    currency: str
    buy_rate: float
    sell_rate: float
    minimum: float  # per order, in ``currency``
    as_of: date
    source: str

    def __post_init__(self) -> None:
        if not (0 <= self.buy_rate < 1 and 0 <= self.sell_rate < 1 and self.minimum >= 0):
            raise ValueError("Cost rates must be fractions from 0 to 1, and the minimum cannot be negative")


# A close within half a percentage point of the limit counts as "at the limit",
# because limit prices are rounded to the price step.
_AT_LIMIT = 0.005


def exchange_kwargs(market: MarketSpec, costs: TransactionCosts) -> Dict[str, Any]:
    """Return the ``exchange_kwargs`` of a Qlib back-test for this market.

    Needs data written by ``qlib_bist.data.export_qlib``, which provides ``$limit``.
    """
    if costs.currency != market.currency:
        raise ValueError(f"Costs are in {costs.currency}, but {market.code} trades in {market.currency}")
    limits: Optional[Tuple[str, str]] = None
    if market.has_price_limits:
        limits = (f"$change >= ($limit - {_AT_LIMIT})", f"$change <= ({_AT_LIMIT} - $limit)")
    return {
        "open_cost": costs.buy_rate,
        "close_cost": costs.sell_rate,
        "min_cost": costs.minimum,
        "trade_unit": market.lot_size,
        "limit_threshold": limits,
        "deal_price": "close",
    }
