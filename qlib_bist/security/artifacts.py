"""Loading of serialized artifacts.

Pickle can run arbitrary code while loading. Every load here needs three things:
the file is inside a trusted directory, its SHA-256 matches a digest recorded
when it was produced, and its contents pass Qlib's restricted unpickler.
"""

import hashlib
import hmac
from pathlib import Path
from typing import Any

from .paths import PathLike, resolve_inside


def sha256_file(path: PathLike) -> str:
    """Return the hexadecimal SHA-256 digest of a file."""
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_verified_pickle(path: PathLike, *, root: PathLike, sha256: str) -> Any:
    """Load a data-only pickle after checking its location and digest.

    There is intentionally no option to allow arbitrary classes. Store models in
    a native format instead of pickle.
    """
    from qlib.utils.pickle_utils import restricted_pickle_loads  # deferred: importing Qlib is slow

    # Hash and parse the same bytes, so the file cannot change in between.
    data = resolve_inside(path, root).read_bytes()
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest().encode(), sha256.lower().encode()):
        raise ValueError(f"SHA-256 mismatch for {str(path)!r}; refusing to load it")
    return restricted_pickle_loads(data)
