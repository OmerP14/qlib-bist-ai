"""Interface that every market data provider implements.

Nothing outside a provider may depend on where data comes from. Replacing a
provider means writing one class with ``terms`` and ``fetch``; Qlib is not involved.
"""

from dataclasses import dataclass
from datetime import date
from typing import Mapping, Optional, Protocol

import pyarrow as pa

from qlib_bist.markets import MarketSpec

from .schemas import SCHEMAS, MarketData


class DataPermissionError(PermissionError):
    """The provider's terms do not clearly allow what was asked."""


@dataclass(frozen=True)
class ProviderTerms:
    """What a provider permits, as read by a person on ``checked_on``.

    ``None`` means unknown or unclear, and is treated as not allowed.
    """

    provider: str
    terms_url: str
    checked_on: date
    automated_access: Optional[bool]
    local_storage: Optional[bool]
    redistribution: Optional[bool]
    commercial_use: Optional[bool]
    evidence: str  # quotation, contract or written permission that supports the answers
    cloud_processing: Optional[bool] = None  # copying the data to a hosted service such as Google Colab

    def require_collection_allowed(self) -> None:
        for permission in ("automated_access", "local_storage"):
            if getattr(self, permission) is not True:
                raise DataPermissionError(f"{self.provider}: {permission} is not confirmed; see {self.terms_url}")


class MarketDataProvider(Protocol):
    """A source of data for one market."""

    @property
    def market(self) -> MarketSpec: ...

    @property
    def terms(self) -> ProviderTerms: ...

    def fetch(self, start: date, end: date) -> Mapping[str, pa.Table]:
        """Return the tables named in ``SCHEMAS`` for ``start`` to ``end``, both included.

        A provider that lacks a dataset returns an empty table, so that the gap
        is visible to the quality checks instead of being filled with a guess.
        """


def collect(provider: MarketDataProvider, start: date, end: date) -> MarketData:
    """Fetch data after checking that the provider's terms allow collecting and storing it."""
    provider.terms.require_collection_allowed()
    if end < start:
        raise ValueError("end is before start")
    tables = provider.fetch(start, end)
    if set(tables) != set(SCHEMAS):
        raise ValueError(f"Provider returned {sorted(tables)}, expected {sorted(SCHEMAS)}")
    return MarketData(market=provider.market, **tables)
