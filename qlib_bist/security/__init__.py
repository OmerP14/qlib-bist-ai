"""Guards applied at the boundary between trusted code and files or services."""

from typing import Any

from .artifacts import load_verified_pickle, sha256_file
from .network import require_loopback
from .paths import UntrustedPathError, resolve_inside

__all__ = [
    "UnsafeConfigError",
    "UntrustedPathError",
    "load_trusted_config",
    "load_verified_pickle",
    "require_loopback",
    "resolve_inside",
    "sha256_file",
]


def __getattr__(name: str) -> Any:
    # Deferred, because only this module needs a YAML parser, which Google Colab does not provide.
    if name in ("UnsafeConfigError", "load_trusted_config"):
        from . import configs

        return getattr(configs, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
