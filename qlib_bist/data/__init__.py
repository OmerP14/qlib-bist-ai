"""Provider-independent market data: schemas, quality checks, storage and index membership.

No provider for real data is implemented. See docs/data/providers.md.
"""

from .membership import SurvivorshipBiasError, UniverseDisclosure, describe_universe, members_on
from .providers import DataPermissionError, MarketDataProvider, ProviderTerms, collect
from .quality import DataQualityError, check_quality
from .schemas import SCHEMAS, MarketData, SchemaError
from .store import load_snapshot, open_database, save_snapshot

__all__ = [
    "SCHEMAS",
    "DataPermissionError",
    "DataQualityError",
    "MarketData",
    "MarketDataProvider",
    "ProviderTerms",
    "SchemaError",
    "SurvivorshipBiasError",
    "UniverseDisclosure",
    "check_quality",
    "collect",
    "describe_universe",
    "load_snapshot",
    "members_on",
    "open_database",
    "save_snapshot",
]
