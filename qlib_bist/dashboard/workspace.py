"""What the dashboard looks at: real BIST data, the invented demonstration, or US data. Never a mixture."""

import argparse
import hashlib
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Tuple

from qlib_bist.config.paths import REPOSITORY_ROOT, RuntimePaths
from qlib_bist.intelligence.commands import ResearchCommands
from qlib_bist.models.governance import ModelRegistry
from qlib_bist.paper_trading.clock import MarketClock
from qlib_bist.paper_trading.database import Database, DatabaseError, ReadOnlyDatabase
from qlib_bist.paper_trading.demo import DATABASE, demo_paths
from qlib_bist.paper_trading.engine import market_clock
from qlib_bist.paper_trading.market import DataUnavailable, MarketContext, latest_snapshot
from qlib_bist.paper_trading.scheduler import Runner
from qlib_bist.paper_trading.settings import SETTINGS_FILE, load_settings


@dataclass(frozen=True)
class Mode:
    key: str
    title: str
    market: str
    demo: bool = False


MODES: Dict[str, Mode] = {
    mode.key: mode
    for mode in (
        Mode("bist", "BIST gerçek veri", "BIST"),
        Mode("demo", "BIST sentetik demo", "BIST", demo=True),
        Mode("us", "ABD izinli veri", "US"),
    )
}
# Windows cannot replace a file that is open: the demo is read and replaced under this lock.
DEMO_LOCK = threading.RLock()


class Workspace(ResearchCommands):
    """Paths, database and clock of one mode. Inherits what the command line already offers."""

    def __init__(
        self,
        mode: Mode,
        root: Optional[RuntimePaths] = None,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        env_file: Path = REPOSITORY_ROOT / ".env",
    ) -> None:
        self.mode, self.now, self.env_file = mode, now, env_file
        self.base = root or RuntimePaths()
        self.paths = demo_paths(self.base) if mode.demo else self.base
        self.folder = self.paths.paper
        self.market, self.demo = mode.market, mode.demo
        self.options = argparse.Namespace(demo=mode.demo, pazar=mode.market)
        self.markets: List[str] = [mode.market]

    @property
    def file(self) -> Path:
        return self.folder / DATABASE

    @property
    def clock(self) -> MarketClock:
        return market_clock(self.market)

    @property
    def currency(self) -> str:
        return self.clock.market.currency

    @property
    def registry(self) -> ModelRegistry:
        return ModelRegistry(self.paths.models / "registry.jsonl")

    @contextmanager
    def open(self) -> Iterator[Database]:  # type: ignore[override]
        """Open the database for reading."""
        with DEMO_LOCK if self.demo else threading.Lock(), ReadOnlyDatabase(self.file) as db:
            yield db

    @contextmanager
    def write(self) -> Iterator[Database]:
        """Open the database for an action of the user."""
        with DEMO_LOCK if self.demo else threading.Lock(), Database(self.file, create=not self.demo) as db:
            row = db.one("SELECT max(is_synthetic) AS s FROM snapshots")
            if row and row["s"] is not None and bool(row["s"]) != self.demo:
                raise DatabaseError("Sentetik ve gerçek veri aynı veritabanında; işlem yapılmadı")
            yield db

    def runner(self, db: Database) -> Runner:  # type: ignore[override]
        return Runner(db, self.paths, load_settings(self.folder), now=lambda: self.moment(db, self.market))

    def version(self, db: Database) -> Tuple[str, ...]:
        """Return a value that changes with anything the pages depend on, for caches."""
        moment = self.moment(db, self.market)
        names = [self.file, *(self.folder / f"{kind}-{self.market}.csv" for kind in ("sektorler", "sirketler"))]
        names += [self.folder / f"bilanco-{self.market}{suffix}" for suffix in (".parquet", ".csv")]
        names += [self.folder / SETTINGS_FILE, self.paths.models / "registry.jsonl"]
        times = [str(path.stat().st_mtime_ns) if path.is_file() else "-" for path in names]
        return (str(self.folder), self.market, str(self.clock.latest_ready(moment)), *times)

    def data_key(self, db: Database) -> Tuple[str, ...]:
        """Return a value that changes with the prices only, so that they are not loaded again after every action."""
        entry = latest_snapshot(db, self.market) or {}
        confirmed = db.rows("SELECT name FROM control WHERE name LIKE 'onay:%' ORDER BY name")
        digest = hashlib.sha256("|".join(row["name"] for row in confirmed).encode()).hexdigest()
        version = self.version(db)
        return (*version[:3], *version[4:8], str(entry.get("name")), str(entry.get("sha256")), digest)

    def context(self, db: Database) -> Optional[MarketContext]:
        """Load the prices, or return ``None`` if there are none that may be used."""
        try:
            return self.runner(db).context(self.market, self.moment(db, self.market))
        except DataUnavailable:
            return None
