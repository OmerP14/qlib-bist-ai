"""Immutable Parquet snapshots, queried in memory with DuckDB.

Snapshots contain data under someone else's licence, so they belong in ``var/``,
which Git ignores.
"""

import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Mapping, Optional

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from qlib_bist.markets import get_market
from qlib_bist.security import sha256_file
from qlib_bist.security.paths import PathLike, resolve_inside

from .quality import check_quality, connect, require_no_errors
from .schemas import SCHEMAS, MarketData

FORMAT_VERSION = 2
_REPORT = "quality_report"


def snapshot_path(root: PathLike, name: str) -> Path:
    """Return the directory for ``name`` below ``root``."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
        raise ValueError(f"Invalid snapshot name: {name!r}")
    return resolve_inside(name, root)


@contextmanager
def new_directory(root: PathLike, name: str) -> Iterator[Path]:
    """Yield a temporary directory that becomes ``root/name`` if the block succeeds.

    An interrupted run leaves no partial result, and an existing one is never replaced.
    """
    target = snapshot_path(root, name)
    if target.exists():
        raise FileExistsError(f"Already exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".incomplete-", dir=target.parent))
    try:
        yield temporary
        os.rename(temporary, target)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def save_snapshot(
    data: MarketData, root: PathLike, name: str, *, index_sizes: Optional[Mapping[str, int]] = None
) -> pa.Table:
    """Check the data, write it as a new snapshot and return the quality report.

    Data with errors is refused, and an existing snapshot is never replaced, so a
    result can always be traced to the exact data behind it.
    """
    report = check_quality(data, index_sizes=index_sizes)
    require_no_errors(report)
    with new_directory(root, name) as temporary:
        digests = {}
        for table_name, table in {**data.tables(), _REPORT: report}.items():
            path = temporary / f"{table_name}.parquet"
            pq.write_table(table, path, compression="zstd")
            digests[path.name] = sha256_file(path)
        manifest = {
            "format_version": FORMAT_VERSION,
            "market": data.market.code,
            "is_synthetic": data.is_synthetic,
            "sha256": digests,
        }
        (temporary / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    return report


def load_snapshot(root: PathLike, name: str) -> MarketData:
    """Load a snapshot after comparing every file with its recorded digest."""
    directory = snapshot_path(root, name)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest["format_version"] != FORMAT_VERSION:
        raise ValueError(f"Unsupported snapshot format: {manifest['format_version']}")
    tables = {}
    for table_name in SCHEMAS:
        path = directory / f"{table_name}.parquet"
        if sha256_file(path) != manifest["sha256"][path.name]:
            raise ValueError(f"SHA-256 mismatch for {path}; the snapshot was modified")
        tables[table_name] = pq.read_table(path)
    return MarketData(market=get_market(manifest["market"]), **tables)


def open_database(data: MarketData) -> duckdb.DuckDBPyConnection:
    """Return an in-memory DuckDB connection with one view per table and no outside access."""
    return connect(data)
