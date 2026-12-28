"""Runs the daily jobs of every market in a normal program window.

Times come from the calendars of the exchanges, so the time zone of the computer
does not matter. Every job is recorded per session; a finished job is not repeated,
an interrupted one is started again, which is safe because its results are saved
together or not at all. Nothing is installed in Windows.
"""

import logging
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Mapping, Optional

from filelock import FileLock, Timeout

from qlib_bist.config.paths import RuntimePaths
from qlib_bist.models.governance import ModelRegistry

from .database import Database, stamp
from .engine import active_portfolios, market_clock, run_cycle, set_up
from .market import DataUnavailable, MarketContext, load_context
from .monitoring import NOT_STARTED, started
from .reports import FileSink, ReportSink, build_report
from .settings import MarketSettings
from .updates import source_of, update

_LOG = logging.getLogger(__name__)
JOBS = ("veri", "dongu", "rapor", "haftalik", "aylik")
JOB_TITLES = {
    "veri": "veri güncelleme",
    "dongu": "sinyal, emir ve değerleme",
    "rapor": "günlük rapor",
    "haftalik": "haftalık rapor",
    "aylik": "aylık rapor",
}
RETRY_AFTER = timedelta(minutes=30)
MAX_ATTEMPTS = 8  # per job and session, to protect the free daily quota
KEPT_BACKUPS = 10  # automatic ones, per market
_POLL_SECONDS = 20.0
STOP = "dur"
HEARTBEAT = "kalp_atisi"


class AlreadyRunning(RuntimeError):
    """Another process is doing the same."""


@contextmanager
def exclusive(folder: Path, name: str) -> Iterator[None]:
    """Hold a lock that the operating system releases even if the process is killed."""
    folder.mkdir(parents=True, exist_ok=True)
    lock = FileLock(folder / f"{name}.lock", timeout=0)
    try:
        lock.acquire()
    except Timeout:
        raise AlreadyRunning("Aynı anda ikinci bir çalışma başlatılamaz; bot zaten çalışıyor.") from None
    try:
        yield
    finally:
        lock.release()


def is_running(folder: Path) -> bool:
    try:
        with exclusive(folder, "bot"):
            return False
    except AlreadyRunning:
        return True


def recover(db: Database, now: datetime) -> int:
    """Mark jobs that were cut off. The caller holds the job lock, so nothing can still be running."""
    with db.transaction():
        count = db.run(
            """UPDATE job_runs SET status = 'YARIDA_KALDI', finished_at = ?, detail = 'Çalışma yarıda kesildi'
               WHERE status = 'CALISIYOR'""",
            [stamp(now)],
        )
        if count:
            db.audit(now, "bot", "yarıda kalan işler", str(count))
    return count


class Runner:
    """Runs the jobs that are due. One instance serves all markets of one database."""

    def __init__(
        self,
        db: Database,
        paths: RuntimePaths,
        settings: Mapping[str, MarketSettings],
        *,
        folder: Optional[Path] = None,
        sink: Optional[ReportSink] = None,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self.db, self.paths, self.settings, self._now = db, paths, settings, now
        self.folder = folder or paths.paper
        self.sink = sink or FileSink(self.folder / "raporlar")
        self.registry = ModelRegistry(paths.models / "registry.jsonl")

    def context(self, market: str, now: datetime) -> MarketContext:
        return load_context(self.db, market_clock(market), now, snapshots=self.paths.snapshots, folder=self.folder)

    def _job(self, job: str, market: str, session: date) -> Optional[Dict]:
        return self.db.one(
            "SELECT * FROM job_runs WHERE job = ? AND market = ? AND session = ?", [job, market, str(session)]
        )

    def _due(self, job: str, market: str, session: date, now: datetime, manual: bool) -> bool:
        entry = self._job(job, market, session)
        if entry is None or entry["status"] == "YARIDA_KALDI":
            return True
        if entry["status"] == "TAMAMLANDI":
            return False
        if manual:
            return True
        waited = entry["finished_at"] is None or stamp(now - RETRY_AFTER) >= entry["finished_at"]
        return entry["attempts"] < MAX_ATTEMPTS and waited

    def _begin(self, job: str, market: str, session: date, now: datetime) -> None:
        self.db.run(
            """INSERT INTO job_runs VALUES (?, ?, ?, 'CALISIYOR', 1, ?, NULL, '')
               ON CONFLICT (job, market, session) DO UPDATE SET status = 'CALISIYOR', attempts = attempts + 1,
               started_at = excluded.started_at, finished_at = NULL, detail = ''""",
            [job, market, str(session), stamp(now)],
        )

    def _end(self, job: str, market: str, session: date, status: str, detail: str) -> None:
        self.db.run(
            "UPDATE job_runs SET status = ?, finished_at = ?, detail = ? WHERE job = ? AND market = ? AND session = ?",
            [status, stamp(self._now()), detail[:2000], job, market, str(session)],
        )

    def run_market(self, market: str, *, manual: bool = False) -> List[str]:
        """Do what is due for the last finished session. Return messages in Turkish."""
        clock, now = market_clock(market), self._now()
        session = clock.latest_ready(now)
        messages = []
        for job in JOBS:
            if job == "haftalik" and not clock.ends_week(session):
                continue
            if job == "aylik" and not clock.ends_month(session):
                continue
            if not self._due(job, market, session, now, manual):
                if self._job(job, market, session)["status"] != "TAMAMLANDI" and job != "veri":  # type: ignore[index]
                    break
                continue
            self._begin(job, market, session, now)
            try:
                status, text = getattr(self, f"_{job}")(market, session)
            except DataUnavailable as problem:
                status, text = "BEKLIYOR", str(problem)
            except Exception as problem:  # one market or job must not stop the bot
                _LOG.exception("%s %s", market, job)
                status, text = "HATA", f"{type(problem).__name__}: {problem}"
            self._end(job, market, session, status, text)
            messages.append(f"[{market}] {JOB_TITLES[job]}: {text}")
            if status != "TAMAMLANDI" and job != "veri":
                break
        return messages

    def _veri(self, market: str, session: date) -> tuple:
        if source_of(self.db, market) is None:
            raise DataUnavailable("DATA_UNAVAILABLE: izinli veri kaynağı yok; işlem yapılmaz.")
        if not self.settings[market].auto_update:
            return "TAMAMLANDI", "Otomatik güncelleme ayarlardan kapalı."
        text = update(self.db, market_clock(market), self._now(), self.paths)
        found = self.context(market, self._now())
        problem = found.incomplete(session)
        return ("BEKLIYOR", f"{text} {problem}") if problem else ("TAMAMLANDI", text)

    def _dongu(self, market: str, session: date) -> tuple:
        now = self._now()  # updating can take a while; orders need the time at which they are really made
        context = self.context(market, now)
        if started(self.db, market):  # opens portfolios that lacked data at the start; never the first ones
            for text in set_up(
                self.db, self.settings[market], context, now, models=self.folder / "modeller", registry=self.registry
            ):
                _LOG.info(text)
        elif not active_portfolios(self.db, market):
            raise DataUnavailable(NOT_STARTED.format(market=market))
        result = run_cycle(self.db, context, self._now(), models=self.folder / "modeller", registry=self.registry)
        text = f"{result.processed} portföy seansı işlendi, {result.orders} emir değerlendirildi."
        if result.waiting:
            return "BEKLIYOR", f"{text} Bekleniyor: {' '.join(result.waiting)}"
        return "TAMAMLANDI", text

    def report(self, market: str, *, kind: str = "gunluk") -> str:
        """Write a report of the current state. ``kind`` is ``gunluk``, ``haftalik`` or ``aylik``."""
        now = self._now()
        try:
            context: Optional[MarketContext] = self.context(market, now)
        except DataUnavailable:
            context = None
        return self.sink.deliver(
            build_report(
                self.db, market_clock(market), now, context=context, kind=kind, models=self.folder / "modeller"
            )
        )

    def _rapor(self, market: str, session: date) -> tuple:
        copies = self.folder / "yedekler"
        copy = copies / f"otomatik-{market}-{session}.db"
        if not copy.exists():
            self.db.backup(copy)
        for old in sorted(copies.glob(f"otomatik-{market}-*.db"))[:-KEPT_BACKUPS]:
            old.unlink()
        return "TAMAMLANDI", self.report(market)

    def _haftalik(self, market: str, session: date) -> tuple:
        return "TAMAMLANDI", self.report(market, kind="haftalik")

    def _aylik(self, market: str, session: date) -> tuple:
        return "TAMAMLANDI", self.report(market, kind="aylik")

    def run_once(self, *, manual: bool = False, markets: Optional[List[str]] = None) -> List[str]:
        """Run everything that is due, the primary market first."""
        messages = []
        with exclusive(self.folder, "is"):
            recover(self.db, self._now())
            for market, settings in self.settings.items():
                if settings.active and (markets is None or market in markets):
                    messages += self.run_market(market, manual=manual)
        return messages

    def run_forever(
        self,
        show: Callable[[str], None],
        *,
        sleep: Callable[[float], None] = time.sleep,
        extras: Callable[[], List[str]] = lambda: [],
    ) -> None:
        """Keep running until a stop is requested or the user presses Ctrl+C.

        ``extras`` runs after the jobs, outside their lock: optional work such as news and
        notifications, which must not be able to stop the bot.
        """
        with exclusive(self.folder, "bot"):
            self.db.set_control(STOP, None)
            self.db.audit(self._now(), "kullanıcı", "bot başladı")
            shown: List[str] = []
            try:
                while self.db.control(STOP) is None:
                    self.db.set_control(HEARTBEAT, stamp(self._now()))
                    messages: List[str] = []
                    try:
                        messages += self.run_once()
                    except AlreadyRunning:
                        pass  # a manual run is busy; look again later
                    try:
                        messages += extras()
                    except Exception as problem:
                        _LOG.warning("extras failed: %s", type(problem).__name__)
                    for message in messages:
                        if message not in shown:  # the same reason for waiting is shown once
                            show(message)
                            shown = [*shown[-20:], message]
                    sleep(_POLL_SECONDS)
            except KeyboardInterrupt:
                pass
            finally:
                self.db.set_control(STOP, None)
                self.db.audit(self._now(), "bot", "bot durdu")
