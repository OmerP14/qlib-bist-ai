"""Provider-independent market data: import, schemas, quality checks, storage and Qlib export.

See docs/data/schemas.md, docs/data/import.md and docs/data/providers.md.
"""

from .importer import DatasetImportError, import_dataset, read_dataset
from .membership import SurvivorshipBiasError, UniverseDisclosure, describe_universe, members_on
from .providers import DataPermissionError, MarketDataProvider, ProviderTerms, collect
from .qlib_export import ExportError, export_qlib, verify_export
from .quality import DataQualityError, check_quality
from .schemas import SCHEMAS, MarketData, SchemaError
from .store import load_snapshot, open_database, save_snapshot

__all__ = [
    "SCHEMAS",
    "DataPermissionError",
    "DataQualityError",
    "DatasetImportError",
    "ExportError",
    "MarketData",
    "MarketDataProvider",
    "ProviderTerms",
    "SchemaError",
    "SurvivorshipBiasError",
    "UniverseDisclosure",
    "check_quality",
    "collect",
    "describe_universe",
    "export_qlib",
    "import_dataset",
    "load_snapshot",
    "members_on",
    "open_database",
    "read_dataset",
    "save_snapshot",
    "verify_export",
]
