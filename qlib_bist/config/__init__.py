"""Runtime configuration."""

from .paths import RuntimePaths
from .runtime import init_qlib

__all__ = ["RuntimePaths", "init_qlib"]
