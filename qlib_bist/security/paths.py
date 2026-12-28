"""Path containment checks."""

from pathlib import Path
from typing import Union

PathLike = Union[str, Path]


class UntrustedPathError(ValueError):
    """A path resolves outside the directory it must stay in."""


def resolve_inside(path: PathLike, root: PathLike) -> Path:
    """Resolve ``path`` (following links) and require it to be inside ``root``.

    Relative paths are interpreted relative to ``root``.
    """
    resolved_root = Path(root).expanduser().resolve()
    resolved = (resolved_root / Path(path).expanduser()).resolve()
    if not resolved.is_relative_to(resolved_root):
        raise UntrustedPathError(f"{str(path)!r} is outside the trusted directory {str(resolved_root)!r}")
    return resolved
