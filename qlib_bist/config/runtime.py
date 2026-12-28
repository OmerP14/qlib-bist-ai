"""Local, offline-first initialisation of Qlib."""

import os
from dataclasses import dataclass
from pathlib import Path

from qlib_bist.security.network import require_loopback
from qlib_bist.security.paths import PathLike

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


def init_qlib(provider_uri: PathLike, *, paths: RuntimePaths = RuntimePaths(), kernels: int = 1) -> None:
    """Initialise Qlib with a local data directory and local experiment tracking.

    BIST rules are not modelled yet. The "us" region is used only because it has
    no China-specific lot size or price limit; it is not a BIST approximation.
    """
    data_dir = Path(provider_uri).expanduser().resolve()
    if not data_dir.is_dir():
        # Checked here because Qlib only logs an error, and its default points
        # at the upstream example dataset.
        raise FileNotFoundError(f"Qlib data directory does not exist: {data_dir}")

    # MLflow reads this at import time, so it is set before importing Qlib.
    os.environ["MLFLOW_DISABLE_TELEMETRY"] = "true"
    import qlib
    from qlib.config import C

    require_loopback(C["redis_host"])
    paths.artifacts.mkdir(parents=True, exist_ok=True)
    qlib.init(
        provider_uri=str(data_dir),
        region="us",
        kernels=kernels,
        expression_cache=None,
        dataset_cache=None,
        exp_manager={
            "class": "LocalExpManager",
            "module_path": "qlib_bist.config.tracking",
            "kwargs": {
                "uri": f"sqlite:///{paths.tracking_db.as_posix()}",
                "default_exp_name": "qlib-bist",
                "artifact_root": str(paths.artifacts),
            },
        },
    )
