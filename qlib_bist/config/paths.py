"""Locations of local state."""

import os
from dataclasses import dataclass, field
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class RuntimePaths:
    """Locations of local state. The default root, ``var/``, is ignored by Git.

    ``QLIB_BIST_VAR`` names another root, for trials that must not touch the user's portfolios.
    """

    root: Path = field(default_factory=lambda: Path(os.environ.get("QLIB_BIST_VAR") or REPOSITORY_ROOT / "var"))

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

    @property
    def responses(self) -> Path:
        """Original answers of data services, so that nothing is requested twice."""
        return self.root / "data" / "responses"

    @property
    def research(self) -> Path:
        """Features, predictions and evaluations of models."""
        return self.root / "research"

    @property
    def models(self) -> Path:
        """Imported model files and the history of model statuses."""
        return self.root / "models"

    @property
    def colab(self) -> Path:
        """Archives prepared for upload to Google Colab."""
        return self.root / "colab"

    @property
    def risk(self) -> Path:
        """State of the emergency halt."""
        return self.root / "risk"

    @property
    def paper(self) -> Path:
        """Paper portfolios: database, settings, models and reports."""
        return self.root / "paper"
