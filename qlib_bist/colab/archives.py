"""Archives for Google Colab, packed from explicit lists.

The repository is never uploaded as a whole. The code archive holds the modules
named below and nothing else, so secrets, local state and Git history cannot be
included by accident. Market data needs a permission for cloud processing.
"""

import hashlib
import io
import re
import shutil
import zipfile
from pathlib import Path
from typing import List, Mapping, Optional

from qlib_bist.data import SCHEMAS, DataPermissionError, load_snapshot
from qlib_bist.data.store import snapshot_path
from qlib_bist.security.paths import PathLike

# Modules the notebooks need. None of them uses the network, reads .env or starts Qlib.
CODE = (
    "qlib_bist/__init__.py",
    "qlib_bist/markets.py",
    *(f"qlib_bist/security/{name}.py" for name in ("__init__", "artifacts", "network", "paths")),
    *(
        f"qlib_bist/data/{name}.py"
        for name in (
            "__init__",
            "calendars",
            "importer",
            "membership",
            "providers",
            "qlib_export",
            "quality",
            "schemas",
            "store",
            "synthetic",
        )
    ),
    *(f"qlib_bist/backtesting/{name}.py" for name in ("__init__", "metrics", "simulator")),
    *(f"qlib_bist/strategies/{name}.py" for name in ("__init__", "decisions")),
    *(
        f"qlib_bist/models/{name}.py"
        for name in ("__init__", "evaluation", "governance", "panel", "portable", "regressors", "walk_forward")
    ),
    *(f"qlib_bist/news/{name}.py" for name in ("__init__", "classify", "evaluation", "examples", "text")),
    *(f"qlib_bist/colab/{name}.py" for name in ("__init__", "archives", "pipeline", "workspace")),
    "notebooks/colab/research_models.py",
    "notebooks/colab/turkish_models.py",
)
DATA_FILES = frozenset({"manifest.json", "quality_report.parquet", *(f"{name}.parquet" for name in SCHEMAS)})
MAX_ARCHIVE_BYTES = 512 * 1024**2
MAX_CONTENT_BYTES = 1024**3

# Providers whose terms were read and do not clearly allow a third-party cloud service. No statement overrides this.
_REFUSED: Mapping[str, str] = {
    "twelve data": "its terms allow storage for internal use and do not mention third-party cloud services",
}


def _pack(files: Mapping[str, bytes]) -> bytes:
    """Return a ZIP archive whose bytes depend on the contents only, so that its digest can be compared."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            entry = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3
            archive.writestr(entry, files[name])
    return buffer.getvalue()


def _write(target: Path, content: bytes) -> str:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return hashlib.sha256(content).hexdigest()


MASTER = "QLIB_AI_BIST_MASTER.ipynb"
_DATA_NAME = "veri.zip"  # inside the code archive


def pack_code(repository: PathLike, target: PathLike, *, data: Optional[bytes] = None) -> str:
    """Write the code archive and return its SHA-256. ``data`` is an archive written by ``pack_data``."""
    root = Path(repository)
    # Line endings differ between checkouts of the same commit.
    files = {name: (root / name).read_bytes().replace(b"\r\n", b"\n") for name in CODE}
    if data is not None:
        files[_DATA_NAME] = data
    return _write(Path(target), _pack(files))


def prepare_upload(
    repository: PathLike,
    folder: PathLike,
    *,
    snapshots: Optional[PathLike] = None,
    data: Optional[str] = None,
    permission: Optional[str] = None,
) -> str:
    """Put the master notebook and one archive into ``folder`` and return the SHA-256 of the archive."""
    target, content = Path(folder), None
    if data is not None:
        if snapshots is None:
            raise ValueError("snapshots is required together with data")
        temporary = target / _DATA_NAME
        try:
            pack_data(snapshots, data, temporary, permission=permission)
            content = temporary.read_bytes()
        finally:
            temporary.unlink(missing_ok=True)
    digest = pack_code(repository, target / "qlib-bist-kod.zip", data=content)
    shutil.copyfile(Path(repository) / "notebooks" / "colab" / MASTER, target / MASTER)
    return digest


def pack_data(snapshots: PathLike, name: str, target: PathLike, *, permission: Optional[str] = None) -> str:
    """Write a snapshot as an archive and return its SHA-256.

    Synthetic data may always be packed. For other data, ``permission`` must say
    who allowed processing on Google's servers and where that is written.
    """
    data = load_snapshot(snapshots, name)
    if not data.is_synthetic:
        for provider in sorted(set(data.provenance["provider"].to_pylist())):
            for refused, reason in _REFUSED.items():
                if refused in provider.lower():
                    raise DataPermissionError(f"{provider} data must not be uploaded: {reason}")
        if permission is None or len(permission.strip()) < 20:
            raise DataPermissionError("State who allowed cloud processing of this data, and where that is written")
    directory = snapshot_path(snapshots, name)
    files = {file: (directory / file).read_bytes() for file in sorted(DATA_FILES)}
    if permission is not None:
        files["cloud-permission.txt"] = permission.strip().encode("utf-8")
    return _write(Path(target), _pack(files))


def unpack(archive: bytes, target: PathLike, allowed: str) -> List[str]:
    """Extract an archive whose every name matches the pattern ``allowed``; otherwise extract nothing."""
    if len(archive) > MAX_ARCHIVE_BYTES:
        raise ValueError("The archive is too large")
    root, contents = Path(target), {}  # type: Path, Dict[str, bytes]
    with zipfile.ZipFile(io.BytesIO(archive)) as source:
        remaining = MAX_CONTENT_BYTES
        for entry in source.infolist():
            if not re.fullmatch(allowed, entry.filename) or entry.filename in contents:
                raise ValueError(f"Unexpected file in the archive: {entry.filename!r}")
            with source.open(entry) as stream:
                contents[entry.filename] = stream.read(remaining + 1)
            remaining -= len(contents[entry.filename])
            if remaining < 0:
                raise ValueError("The contents of the archive are too large")
    root.mkdir(parents=True, exist_ok=True)
    for name, content in contents.items():
        (root / name).write_bytes(content)
    return sorted(contents)
