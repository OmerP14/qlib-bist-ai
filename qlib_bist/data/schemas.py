"""Table schemas for market data. One ``MarketData`` holds one market.

Conventions used by every table:

- Prices are raw, as traded, in the currency of the market. Adjusted prices are derived later
  from ``corporate_actions`` and are never stored as if they were observations.
- Validity intervals are half-open: ``valid_from`` is included, ``valid_to`` is
  not, and a null end means "still valid".
- Dates are trading dates on the exchange. Timestamps are stored in UTC, and must
  carry a time zone when they come in.
- ``announced_at`` is when the public could first know a fact. Research code must
  filter on it to avoid look-ahead bias.
- ``provenance_id`` links each row to the source it came from.
"""

from dataclasses import dataclass, fields
from typing import Dict, Tuple

import pyarrow as pa
import pyarrow.compute as pc

from qlib_bist.markets import MarketSpec

INSTRUMENT_KINDS = ("share", "etf", "index")
SESSION_TYPES = ("full", "half", "closed")
ACTION_TYPES = ("split", "bonus_issue", "rights_issue", "cash_dividend", "merger", "demerger")

_UTC = pa.timestamp("us", tz="UTC")


class SchemaError(ValueError):
    """A table does not match its schema."""


def _schema(**columns: Tuple[pa.DataType, bool]) -> pa.Schema:
    return pa.schema([pa.field(name, kind, nullable=nullable) for name, (kind, nullable) in columns.items()])


def _required(kind: pa.DataType) -> Tuple[pa.DataType, bool]:
    return kind, False


def _optional(kind: pa.DataType) -> Tuple[pa.DataType, bool]:
    return kind, True


SCHEMAS: Dict[str, pa.Schema] = {
    # One row per ticker period. instrument_id stays the same when a ticker changes.
    "instruments": _schema(
        instrument_id=_required(pa.string()),
        symbol=_required(pa.string()),
        exchange=_required(pa.string()),  # ISO 10383 code, one of the market's exchanges
        kind=_required(pa.string()),  # indices have prices but cannot be traded
        name=_required(pa.string()),
        isin=_optional(pa.string()),
        valid_from=_required(pa.date32()),
        valid_to=_optional(pa.date32()),  # delisting date for the last ticker
        provenance_id=_required(pa.string()),
    ),
    "daily_prices": _schema(
        instrument_id=_required(pa.string()),
        date=_required(pa.date32()),
        open=_required(pa.float64()),
        high=_required(pa.float64()),
        low=_required(pa.float64()),
        close=_required(pa.float64()),
        volume=_required(pa.int64()),  # shares
        turnover=_optional(pa.float64()),  # in the market's currency
        provenance_id=_required(pa.string()),
    ),
    # Every calendar day, including closed ones, so that a gap is detectable.
    "trading_calendar": _schema(
        date=_required(pa.date32()),
        session_type=_required(pa.string()),
        open_at=_optional(_UTC),
        close_at=_optional(_UTC),
        provenance_id=_required(pa.string()),
    ),
    "corporate_actions": _schema(
        action_id=_required(pa.string()),
        instrument_id=_required(pa.string()),
        action_type=_required(pa.string()),
        announced_at=_required(_UTC),
        ex_date=_required(pa.date32()),
        share_ratio=_optional(pa.float64()),  # shares held after, per share held before
        cash_per_share=_optional(pa.float64()),  # gross
        subscription_price=_optional(pa.float64()),  # rights issues
        provenance_id=_required(pa.string()),
    ),
    "index_membership": _schema(
        index_code=_required(pa.string()),
        instrument_id=_required(pa.string()),
        announced_at=_required(_UTC),
        valid_from=_required(pa.date32()),
        valid_to=_optional(pa.date32()),
        provenance_id=_required(pa.string()),
    ),
    "market_segments": _schema(
        instrument_id=_required(pa.string()),
        segment=_required(pa.string()),
        valid_from=_required(pa.date32()),
        valid_to=_optional(pa.date32()),
        provenance_id=_required(pa.string()),
    ),
    # General rule per segment. Exceptions such as first trading days are not modelled.
    "price_limits": _schema(
        segment=_required(pa.string()),
        limit_ratio=_required(pa.float64()),  # 0.10 means 10% up or down
        valid_from=_required(pa.date32()),
        valid_to=_optional(pa.date32()),
        provenance_id=_required(pa.string()),
    ),
    "provenance": _schema(
        provenance_id=_required(pa.string()),
        provider=_required(pa.string()),
        source=_required(pa.string()),  # URL or description, never containing credentials
        retrieved_at=_required(_UTC),
        content_sha256=_optional(pa.string()),  # of the original file, if there was one
        terms_url=_optional(pa.string()),
        redistribution_allowed=_required(pa.bool_()),
        is_synthetic=_required(pa.bool_()),
    ),
}

# Columns that identify a row. The quality checks report duplicates.
KEYS: Dict[str, Tuple[str, ...]] = {
    "instruments": ("instrument_id", "valid_from"),
    "daily_prices": ("instrument_id", "date"),
    "trading_calendar": ("date",),
    "corporate_actions": ("action_id",),
    "index_membership": ("index_code", "instrument_id", "valid_from"),
    "market_segments": ("instrument_id", "valid_from"),
    "price_limits": ("segment", "valid_from"),
    "provenance": ("provenance_id",),
}

_ALLOWED_VALUES = {
    ("trading_calendar", "session_type"): SESSION_TYPES,
    ("corporate_actions", "action_type"): ACTION_TYPES,
    ("instruments", "kind"): INSTRUMENT_KINDS,
}

# Output of the quality checks; stored next to the data it describes.
QUALITY_REPORT_SCHEMA = _schema(
    dataset=_required(pa.string()),
    check=_required(pa.string()),
    severity=_required(pa.string()),  # "error" or "warning"
    subject=_optional(pa.string()),  # instrument, index or segment
    date=_optional(pa.date32()),
    detail=_required(pa.string()),
)


def conform(name: str, table: pa.Table) -> pa.Table:
    """Return ``table`` with exactly the columns and types of schema ``name``, or raise ``SchemaError``."""
    schema = SCHEMAS[name]
    if set(table.column_names) != set(schema.names):
        missing, extra = set(schema.names) - set(table.column_names), set(table.column_names) - set(schema.names)
        raise SchemaError(f"{name}: missing columns {sorted(missing)}, unexpected columns {sorted(extra)}")
    table = table.select(schema.names)
    for field in schema:
        source = table.schema.field(field.name).type
        if pa.types.is_timestamp(field.type) and not pa.types.is_null(source) and getattr(source, "tz", None) is None:
            # Casting would silently read a naive time as UTC.
            raise SchemaError(f"{name}.{field.name}: a timestamp with a time zone is required")
        if table[field.name].null_count and not field.nullable:
            raise SchemaError(f"{name}.{field.name}: null values are not allowed")
    try:
        table = table.cast(schema)
    except (pa.ArrowInvalid, pa.ArrowNotImplementedError) as error:
        raise SchemaError(f"{name}: {error}") from error
    for (dataset, column), allowed in _ALLOWED_VALUES.items():
        if dataset == name:
            _require_values(name, column, table, allowed)
    return table


def _require_values(name: str, column: str, table: pa.Table, allowed: Tuple[str, ...]) -> None:
    unknown = set(pc.unique(table[column]).to_pylist()) - set(allowed)
    if unknown:
        raise SchemaError(f"{name}.{column}: unknown values {sorted(unknown)}")


@dataclass(frozen=True)
class MarketData:
    """One consistent set of tables for one market. Every table is checked against its schema on creation."""

    market: MarketSpec
    instruments: pa.Table
    daily_prices: pa.Table
    trading_calendar: pa.Table
    corporate_actions: pa.Table
    index_membership: pa.Table
    market_segments: pa.Table
    price_limits: pa.Table
    provenance: pa.Table

    def __post_init__(self) -> None:
        for name, table in self.tables().items():
            object.__setattr__(self, name, conform(name, table))
        _require_values("instruments", "exchange", self.instruments, self.market.exchanges)
        for name in ("market_segments", "price_limits"):
            _require_values(name, "segment", getattr(self, name), self.market.segments)

    def tables(self) -> Dict[str, pa.Table]:
        return {field.name: getattr(self, field.name) for field in fields(self) if field.name != "market"}

    @property
    def is_synthetic(self) -> bool:
        """True if any part of the data is synthetic."""
        return bool(pc.any(self.provenance["is_synthetic"]).as_py())
