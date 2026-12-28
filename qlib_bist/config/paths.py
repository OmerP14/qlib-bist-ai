"""Locations of local state."""

from dataclasses import dataclass
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class RuntimePaths:
    """Locations of local state. The default root, ``var/``, is ignored by Git."""

    root: Path = REPOSITORY_ROOT / "var"

    @property
    def tracking_db(self) -> Path:
        return self.root / "mlflow" / "tracking.db"

    @property
    def artifacts(self) -> Path:
        return self.root / "mlflow" / "artifacts"

    @property
    def snapshots(self) -> Path:
        return self.root / "data" / "snapshots"

    @property
    def qlib_data(self) -> Path:
        return self.root / "data" / "qlib"
