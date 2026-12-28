"""Import of local CSV and Parquet files that the user is authorised to use.

A dataset is a directory with ``dataset.toml`` and one file per table, such as
``daily_prices.csv``. See docs/data/import.md. Nothing is downloaded, guessed or
filled in: a file is either imported exactly or refused with a reason.
"""

import hashlib
import hmac
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import pyarrow as pa
import pyarrow.csv as pa_csv
import pyarrow.parquet as pq

from qlib_bist.markets import MarketSpec, get_market
from qlib_bist.security import resolve_inside
from qlib_bist.security.paths import PathLike

from .calendars import builtin_calendar, session_time
from .schemas import SCHEMAS, MarketData, conform

DESCRIPTION_FILE = "dataset.toml"
MAX_FILE_BYTES = 256 * 1024**2
MAX_UNCOMPRESSED_BYTES = 1024**3
_MAX_DESCRIPTION_BYTES = 64 * 1024

IMPORTABLE = tuple(name for name in SCHEMAS if name != "provenance")
REQUIRED = ("instruments", "trading_calendar")

_DESCRIPTION_TYPES = {
    "market": str,
    "provider": str,
    "source": str,
    "retrieved_at": datetime,
    "authorisation": str,
    "redistribution_allowed": bool,
    "is_synthetic": bool,
}
_OPTIONAL_TYPES = {"terms_url": str, "sha256": dict, "builtin_calendar": dict, "exclude_prices": dict}


class DatasetImportError(ValueError):
    """A dataset cannot be imported."""


@dataclass(frozen=True)
class LocalDataset:
    """Tables read from a directory, not yet combined into ``MarketData``."""

    market: MarketSpec
    tables: Mapping[str, pa.Table]  # every table except those that were not provided
    provenance: pa.Table
    # Known errors of the source as {(instrument, date): reason}. The rows are left out, never corrected.
    excluded_prices: Mapping[Tuple[str, date], str] = field(default_factory=dict)


def _excluded_prices(entries: Mapping[str, Any]) -> Dict[Tuple[str, date], str]:
    result = {}
    for instrument, days in entries.items():
        if not isinstance(days, dict) or not all(
            isinstance(reason, str) and reason.strip() for reason in days.values()
        ):
            raise DatasetImportError(f"exclude_prices.{instrument} needs entries of the form 2024-01-31 = 'reason'")
        for day, reason in days.items():
            try:
                result[instrument, date.fromisoformat(day)] = reason
            except ValueError as error:
                raise DatasetImportError(f"exclude_prices.{instrument}: {day!r} is not a date") from error
    return result


def without_excluded(rows: pa.Table, excluded: Mapping[Tuple[str, date], str]) -> pa.Table:
    """Remove the excluded price rows. An entry that matches nothing is an error, because it is probably a typo."""
    keys = list(zip(rows["instrument_id"].to_pylist(), rows["date"].to_pylist()))
    unknown = set(excluded) - set(keys)
    if unknown:
        raise DatasetImportError(f"exclude_prices names rows that do not exist: {sorted(unknown)}")
    return rows.filter(pa.array([key not in excluded for key in keys], type=pa.bool_()))


def _read_bytes(path: Path, limit: int) -> bytes:
    # One read: the bytes that are measured and hashed are the bytes that are parsed.
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise DatasetImportError(f"{path.name}: larger than the limit of {limit} bytes")
    return data


def _read_description(root: Path) -> Dict[str, Any]:
    path = resolve_inside(DESCRIPTION_FILE, root)
    if not path.is_file():
        raise DatasetImportError(f"{DESCRIPTION_FILE} is missing")
    try:
        description = tomllib.loads(_read_bytes(path, _MAX_DESCRIPTION_BYTES).decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise DatasetImportError(f"{DESCRIPTION_FILE}: {error}") from error
    unknown = set(description) - set(_DESCRIPTION_TYPES) - set(_OPTIONAL_TYPES)
    if unknown:
        raise DatasetImportError(f"{DESCRIPTION_FILE}: unknown entries {sorted(unknown)}")
    for key, kind in {**_DESCRIPTION_TYPES, **_OPTIONAL_TYPES}.items():
        if key not in description:
            if key in _DESCRIPTION_TYPES:
                raise DatasetImportError(f"{DESCRIPTION_FILE}: {key} is missing")
        elif type(description[key]) is not kind:
            raise DatasetImportError(f"{DESCRIPTION_FILE}: {key} must be of type {kind.__name__}")
        elif kind is str and not description[key].strip():
            raise DatasetImportError(f"{DESCRIPTION_FILE}: {key} is empty")
    if description["retrieved_at"].tzinfo is None:
        raise DatasetImportError(f"{DESCRIPTION_FILE}: retrieved_at needs a time zone")
    return description


def _find_files(root: Path) -> Dict[str, Path]:
    files: Dict[str, Path] = {}
    for entry in sorted(root.iterdir()):
        if entry.name == DESCRIPTION_FILE:
            continue
        # A misspelt name must not be skipped silently, so anything unexpected is refused.
        if entry.suffix not in (".csv", ".parquet") or entry.stem not in IMPORTABLE or not entry.is_file():
            raise DatasetImportError(f"Unexpected entry {entry.name!r}; expected <table>.csv or <table>.parquet")
        if entry.stem in files:
            raise DatasetImportError(f"{entry.stem} is present as both CSV and Parquet")
        files[entry.stem] = resolve_inside(entry, root)
    return files


def _csv_types(name: str) -> Dict[str, pa.DataType]:
    types = {field.name: field.type for field in SCHEMAS[name] if field.name != "provenance_id"}
    if name == "trading_calendar":
        # Exchange clock times are easier to write than UTC timestamps, and safer around clock changes.
        del types["open_at"], types["close_at"]
        types.update(open_time=pa.string(), close_time=pa.string())
    return types


def csv_columns(name: str) -> List[str]:
    """Return the columns that the CSV file of a table must have."""
    return list(_csv_types(name))


def _parse_csv(name: str, data: bytes, market: MarketSpec) -> pa.Table:
    types = _csv_types(name)
    header = data.split(b"\n", 1)[0].decode("utf-8-sig").strip("\r")
    columns = [column.strip('"') for column in header.split(",")]
    if sorted(columns) != sorted(types):
        raise DatasetImportError(f"{name}.csv: the columns must be exactly {', '.join(types)}")
    table = pa_csv.read_csv(
        pa.BufferReader(data),
        convert_options=pa_csv.ConvertOptions(
            column_types=types,
            null_values=[""],  # "NA", "-" or "0.0.0" are errors, not missing values
            strings_can_be_null=True,
            timestamp_parsers=[pa_csv.ISO8601],
        ),
    )
    if name != "trading_calendar":
        return table

    def moment(day: Optional[date], text: Optional[str]) -> Optional[datetime]:
        if text is None or day is None:
            return None
        return session_time(day, datetime.strptime(text, "%H:%M").time(), market.timezone)

    days = table["date"].to_pylist()
    for source, target in (("open_time", "open_at"), ("close_time", "close_at")):
        values = [moment(day, text) for day, text in zip(days, table[source].to_pylist())]
        table = table.drop_columns(source).append_column(
            target, pa.array(values, SCHEMAS["trading_calendar"].field(target).type)
        )
    return table


def _parse_parquet(name: str, data: bytes) -> pa.Table:
    file = pq.ParquetFile(pa.BufferReader(data))
    size = sum(file.metadata.row_group(i).total_byte_size for i in range(file.metadata.num_row_groups))
    if size > MAX_UNCOMPRESSED_BYTES:
        raise DatasetImportError(f"{name}.parquet: larger than {MAX_UNCOMPRESSED_BYTES} bytes when uncompressed")
    table = file.read()
    if "provenance_id" in table.column_names:
        raise DatasetImportError(f"{name}.parquet: provenance_id is assigned by the importer")
    return table


def read_dataset(directory: PathLike) -> LocalDataset:
    """Read and parse a dataset directory without checking the quality of its contents."""
    root = Path(directory).expanduser().resolve(strict=True)
    description = _read_description(root)
    market = get_market(description["market"])
    files = _find_files(root)
    expected: Dict[str, str] = description.get("sha256", {})
    if set(expected) - {path.name for path in files.values()}:
        raise DatasetImportError(f"{DESCRIPTION_FILE}: sha256 lists files that do not exist")

    tables: Dict[str, pa.Table] = {}
    provenance: List[Dict[str, Any]] = []

    def add_source(identifier: str, source: str, digest: Optional[str]) -> None:
        provenance.append(
            {
                "provenance_id": identifier,
                "provider": description["provider"],
                "source": source,
                "retrieved_at": description["retrieved_at"],
                "content_sha256": digest,
                "terms_url": description.get("terms_url"),
                "redistribution_allowed": description["redistribution_allowed"],
                "is_synthetic": description["is_synthetic"],
            }
        )

    for name, path in files.items():
        data = _read_bytes(path, MAX_FILE_BYTES)
        digest = hashlib.sha256(data).hexdigest()
        if path.name in expected and not hmac.compare_digest(
            str(expected[path.name]).lower().encode(), digest.encode()
        ):
            raise DatasetImportError(f"{path.name}: SHA-256 is {digest}, which differs from {DESCRIPTION_FILE}")
        try:
            table = _parse_csv(name, data, market) if path.suffix == ".csv" else _parse_parquet(name, data)
        except DatasetImportError:
            raise
        except (pa.ArrowException, ValueError) as error:
            raise DatasetImportError(f"{path.name}: {error}") from error
        identifier = f"{name}-{digest[:16]}"
        table = table.append_column("provenance_id", pa.array([identifier] * table.num_rows, pa.string()))
        tables[name] = conform(name, table)
        add_source(
            identifier, f"{description['source']} [{path.name}; authorisation: {description['authorisation']}]", digest
        )

    if "builtin_calendar" in description:
        period = description["builtin_calendar"]
        if "trading_calendar" in tables or set(period) != {"start", "end"}:
            raise DatasetImportError("builtin_calendar needs only start and end, and no trading_calendar file")
        identifier = f"{market.code.lower()}-calendar"
        tables["trading_calendar"], calendar_source = builtin_calendar(
            market, period["start"], period["end"], provenance_id=identifier
        )
        add_source(identifier, calendar_source, None)
    excluded = _excluded_prices(description.get("exclude_prices", {}))
    if "daily_prices" in tables:
        tables["daily_prices"] = without_excluded(tables["daily_prices"], excluded)
    return LocalDataset(market, tables, pa.Table.from_pylist(provenance, schema=SCHEMAS["provenance"]), excluded)


def import_dataset(directory: PathLike) -> MarketData:
    """Read a dataset directory into ``MarketData``.

    Optional tables that are absent become empty; the quality report then says
    which conclusions are impossible. Pass the result to ``save_snapshot``, which
    refuses data with errors.
    """
    dataset = read_dataset(directory)
    for name in (*REQUIRED, "daily_prices"):
        if name not in dataset.tables:
            raise DatasetImportError(f"{name} is missing")
    tables = {name: dataset.tables.get(name, SCHEMAS[name].empty_table()) for name in IMPORTABLE}
    return MarketData(market=dataset.market, provenance=dataset.provenance, **tables)
