"""Local, offline-first initialisation of Qlib."""

import os
from pathlib import Path
from typing import Any, Mapping

from qlib_bist.security.network import require_loopback
from qlib_bist.security.paths import PathLike

from .paths import RuntimePaths


def init_qlib(provider_uri: PathLike, *, paths: RuntimePaths = RuntimePaths(), kernels: int = 1) -> Mapping[str, Any]:
    """Initialise Qlib with a data directory written by ``export_qlib`` and local experiment tracking.

    Returns the manifest of the data, including its market, currency and whether it
    is synthetic. The same facts are attached to every experiment run.

    The "us" region is used for every market, only because it has no China-specific
    lot size or price limit. Market rules come from ``qlib_bist.markets``.
    """
    data_dir = Path(provider_uri).expanduser().resolve()
    if not data_dir.is_dir():
        # Checked here because Qlib only logs an error, and its default points
        # at the upstream example dataset.
        raise FileNotFoundError(f"Qlib data directory does not exist: {data_dir}")

    from qlib_bist.data.qlib_export import verify_export

    manifest = verify_export(data_dir)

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
    C["bist_run_tags"] = {
        "data_label": manifest["label"],
        "data_market": manifest["market"],
        "data_currency": manifest["currency"],
        "data_snapshot": manifest["snapshot"]["name"],
        "data_snapshot_sha256": manifest["snapshot"]["manifest_sha256"],
    }
    return manifest
