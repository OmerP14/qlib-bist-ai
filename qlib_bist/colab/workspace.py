"""State of a Colab session: every step is stored, and repeated only if it is missing.

Each notebook runs on its own temporary machine. A step therefore first looks for
its stored result and otherwise computes it again from the data, which gives the
same numbers. Results carry the digest of the data and settings behind them.

Texts for the user are in Turkish.
"""

import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

import pandas as pd

from qlib_bist.backtesting import information_coefficients
from qlib_bist.data import MarketData, check_quality, load_snapshot, save_snapshot
from qlib_bist.data.synthetic import synthetic_market
from qlib_bist.models.panel import compact_panel, input_names, label_name
from qlib_bist.models.regressors import FittedModel, ModelSpec, excess, train
from qlib_bist.models.walk_forward import TRAINING_STEP, walk_forward
from qlib_bist.security import sha256_file

from .archives import DATA_FILES, _pack, unpack

SYNTHETIC_NOTICE = "SENTETİK VERİ: Bu sonuçlar uydurma fiyatlardan gelir, piyasa performansı değildir."
REAL_NOTICE = "GERÇEK VERİ: Sonuçlar araştırma çıktısıdır, yatırım tavsiyesi değildir."
EXPLORATORY_NOTICE = "KEŞİF AMAÇLI: Bu dönemin sonuçları daha önce görüldü; bağımsız test sayılmaz."
LIBRARIES = ("numpy", "pandas", "scikit-learn", "scipy", "pyarrow", "duckdb")
_WORK_FILES = r"(data/(cloud-permission\.txt|[a-z_]+\.(parquet|json))|(panel|fold)-[0-9a-f]{16}\.parquet)"


def environment() -> Dict[str, Any]:
    """Describe the machine and library versions. Record this with every result."""
    versions = {}
    for name in LIBRARIES:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = "yok"
    memory = None
    if hasattr(os, "sysconf") and "SC_PHYS_PAGES" in getattr(os, "sysconf_names", {}):
        memory = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3, 1)
    return {
        "python": platform.python_version(),
        "libraries": versions,
        "cpus": os.cpu_count(),
        "memory_gb": memory,
        "free_disk_gb": round(shutil.disk_usage(".").free / 1024**3, 1),
        "gpu": shutil.which("nvidia-smi") is not None,
    }


class Workspace:
    """Stored inputs and results of one session, below ``root``."""

    def __init__(self, root: str = "calisma") -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._data: Optional[MarketData] = None

    # --- Data ---

    def use_archive(self, archive: bytes, sha256: str) -> None:
        """Use an uploaded data archive whose digest was shown by ``python -m qlib_bist.colab data``."""
        if hashlib.sha256(archive).hexdigest() != sha256.strip().lower():
            raise ValueError("SHA-256 uyuşmuyor. Dosya eksik yüklenmiş veya değiştirilmiş olabilir.")
        if (self.root / "data").exists():
            raise ValueError("Bu oturumda zaten veri var. Başka veri için yeni bir oturum açın.")
        names = "|".join(name.replace(".", r"\.") for name in sorted(DATA_FILES))
        unpack(archive, self.root / "data", rf"{names}|cloud-permission\.txt")
        self._data = load_snapshot(self.root, "data")

    def use_packed(self, path: str = "kod/veri.zip") -> None:
        """Use the data inside the code archive, whose digest was already compared when it was opened."""
        if not Path(path).is_file():
            raise ValueError("Pakette veri yok. Paketi --veri ve --izin seçenekleriyle yeniden hazırlayın.")
        content = Path(path).read_bytes()
        self.use_archive(content, hashlib.sha256(content).hexdigest())

    def data(self) -> MarketData:
        """Return the data of this session. Without an upload, an invented market is created."""
        if self._data is None:
            if not (self.root / "data").exists():
                save_snapshot(synthetic_market(), self.root, "data")
            self._data = load_snapshot(self.root, "data")
        return self._data

    @property
    def digest(self) -> str:
        self.data()
        return sha256_file(self.root / "data" / "manifest.json")

    def notice(self, years: Sequence[int] = ()) -> str:
        """Return the text to show next to every result."""
        from qlib_bist.models.governance import is_exploratory

        data = self.data()
        text = SYNTHETIC_NOTICE if data.is_synthetic else REAL_NOTICE
        if years and not data.is_synthetic:
            if is_exploratory(data.market.code, date(min(years), 1, 1), date(max(years), 12, 31)):
                text = f"{text} {EXPLORATORY_NOTICE}"
        return text

    def quality(self) -> pd.DataFrame:
        """Return the number of findings per check."""
        report = check_quality(self.data()).to_pandas()
        return report.groupby(["severity", "dataset", "check"]).size().rename("count").reset_index()

    # --- Steps ---

    def _key(self, *parts: Any) -> str:
        return hashlib.sha256(json.dumps([self.digest, *parts], default=str).encode()).hexdigest()[:16]

    def panel(self, horizons: Sequence[int] = (5, 20), lags: int = 0) -> pd.DataFrame:
        """Return inputs and labels."""
        path = self.root / f"panel-{self._key(list(horizons), lags)}.parquet"
        if path.exists():
            return pd.read_parquet(path)
        panel = compact_panel(self.data(), horizons, lags=lags)
        self._store(panel, path)
        return panel

    @staticmethod
    def _store(table: pd.DataFrame, path: Path) -> None:
        # Written under another name first, so that an interrupted session leaves no half-written result.
        temporary = path.with_suffix(".tmp")
        table.to_parquet(temporary)
        os.replace(temporary, path)

    def predictions(self, spec: ModelSpec, panel: pd.DataFrame, horizon: int, years: Iterable[int]) -> pd.Series:
        """Return walk-forward predictions. Each year is stored, so an interrupted run continues where it stopped."""
        versions = environment()["libraries"]
        parts: List[pd.Series] = []
        for year in years:
            key = self._key(spec.name, input_names(panel), horizon, year, versions)
            path = self.root / f"fold-{key}.parquet"
            if not path.exists():
                values, _ = walk_forward(spec, panel, horizon, [year], {"sha256": self.digest})
                self._store(values.to_frame(), path)
                print(f"  {spec.name}, {year}: hesaplandı")
            parts.append(pd.read_parquet(path)["prediction"])
        return pd.concat(parts)

    def compare(
        self, specs: Sequence[ModelSpec], panel: pd.DataFrame, horizon: int, years: Sequence[int]
    ) -> pd.DataFrame:
        """Return the information coefficients of several models over the same years."""
        outcome = excess(panel[label_name(horizon)])
        rows = []
        for spec in specs:
            figures = information_coefficients(self.predictions(spec, panel, horizon, years), outcome, horizon)
            rows.append({"model": spec.name, **figures})
        return pd.DataFrame(rows)

    def final_model(self, spec: ModelSpec, panel: pd.DataFrame, horizon: int) -> FittedModel:
        """Train on every day whose label is known."""
        level = panel.index.get_level_values("datetime")
        known = level.unique().sort_values()[: -(horizon + 1)][::-TRAINING_STEP]
        return train(spec, panel[level.isin(known)], label_name(horizon), input_names(panel), {"sha256": self.digest})

    # --- Between sessions ---

    def pack(self) -> bytes:
        """Return all stored results as an archive to download. It contains the session's data."""
        files = {
            p.relative_to(self.root).as_posix(): p.read_bytes() for p in sorted(self.root.rglob("*")) if p.is_file()
        }
        return _pack({name: content for name, content in files.items() if not name.endswith(".tmp")})

    def restore(self, archive: bytes) -> None:
        """Continue from an archive written by ``pack`` in an earlier session of yours."""
        if any(self.root.iterdir()):
            raise ValueError("Çalışma klasörü boş değil. Geri yüklemeyi yeni bir oturumda, ilk adımda yapın.")
        (self.root / "data").mkdir()
        unpack(archive, self.root, _WORK_FILES)
        self._data = load_snapshot(self.root, "data")
