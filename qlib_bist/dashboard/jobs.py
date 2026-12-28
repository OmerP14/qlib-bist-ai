"""Work that must happen exactly once, although Streamlit runs a page again after every click."""

import logging
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, List, Optional

_LOG = logging.getLogger(__name__)
Show = Callable[[str], None]


class Busy(RuntimeError):
    """Another job of the dashboard is still running."""


@dataclass
class Job:
    title: str
    started_at: datetime = field(default_factory=datetime.now)
    messages: List[str] = field(default_factory=list)
    running: bool = True
    failed: bool = False


class Jobs:
    """One slow job at a time for the whole dashboard, whatever happens to the page that started it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.last: Optional[Job] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def busy(self) -> bool:
        return self.last is not None and self.last.running

    def start(self, title: str, work: Callable[[Show], None], *, clean: Callable[[str], str] = str) -> Job:
        with self._lock:
            if self.busy:
                raise Busy(f"Önce süren iş bitmeli: {self.last.title if self.last else ''}")
            job = self.last = Job(title)
        self._thread = threading.Thread(target=self._run, args=(job, work, clean), name="panel-isi", daemon=True)
        self._thread.start()
        return job

    @staticmethod
    def _run(job: Job, work: Callable[[Show], None], clean: Callable[[str], str]) -> None:
        try:
            work(lambda text: job.messages.append(clean(text)))
        except Exception as problem:
            job.failed = True
            job.messages.append(clean(explain(problem)))
        finally:
            job.running = False

    def wait(self, seconds: float = 60) -> None:
        if self._thread is not None:
            self._thread.join(seconds)

    def dismiss(self) -> None:
        with self._lock:
            if not self.busy:
                self.last = None


def explain(problem: Exception) -> str:
    """Return a text for the user. Details of unexpected errors go to the terminal only."""
    if isinstance(problem, (OSError, ValueError, RuntimeError)) and str(problem):
        return str(problem)
    _LOG.error("Unexpected error", exc_info=problem)
    return f"Beklenmeyen hata ({type(problem).__name__}). Ayrıntı panelin açıldığı pencerede."


class Tickets:
    """A ticket is issued with a confirmation dialog and is good for one action, so a double click does nothing."""

    def __init__(self) -> None:
        self._lock, self._open = threading.Lock(), set[str]()

    def issue(self) -> str:
        ticket = secrets.token_hex(8)
        with self._lock:
            self._open.add(ticket)
        return ticket

    def use(self, ticket: str) -> bool:
        with self._lock:
            known = ticket in self._open
            self._open.discard(ticket)
            return known


JOBS, TICKETS = Jobs(), Tickets()
