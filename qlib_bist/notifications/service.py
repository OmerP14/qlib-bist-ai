"""Everything optional that runs next to the paper portfolios: news and notifications.

The scheduler calls ``Extras.run`` after its own jobs. No problem in here may
reach the scheduler, and nothing in here changes a portfolio.
"""

import logging
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Mapping, Optional, Sequence

from qlib_bist.config.paths import REPOSITORY_ROOT
from qlib_bist.news.companies import read_directory
from qlib_bist.news.items import NewsProvider
from qlib_bist.news.service import news_settings, providers, refresh
from qlib_bist.paper_trading.database import Database
from qlib_bist.paper_trading.settings import read_extra

from .collect import collect
from .outbox import Sender, deliver
from .telegram import Telegram, read_credentials, telegram_settings

_LOG = logging.getLogger(__name__)


class Extras:
    """News and notifications of one database."""

    def __init__(
        self,
        db: Database,
        folder: Path,
        now: Callable[[], datetime],
        *,
        sources: Optional[Sequence[NewsProvider]] = None,
        sender: Optional[Sender] = None,
        names: Optional[Mapping[str, str]] = None,
        env_file: Path = REPOSITORY_ROOT / ".env",
    ) -> None:
        self.db, self.folder, self.now = db, folder, now
        self._sources, self._sender, self._names, self._env = sources, sender, names, env_file

    def _guarded(self, title: str, step: Callable[[], List[str]]) -> List[str]:
        try:
            return step()
        except Exception as problem:  # optional parts must never stop the bot
            _LOG.warning("%s failed: %s", title, type(problem).__name__)
            return [f"[{title}] çalışmadı, portföyler etkilenmedi: {str(problem)[:300]}"]

    def news(self, *, force: bool = False) -> List[str]:
        settings = news_settings(read_extra(self.folder, "haber"))
        sources = providers(settings) if self._sources is None else self._sources
        if not sources:
            return []
        directory = read_directory("BIST", self.folder, self._names)
        return refresh(self.db, sources, directory, self.now, minutes=settings.minutes, force=force)

    def notifications(self) -> List[str]:
        settings = telegram_settings(read_extra(self.folder, "telegram"))
        new = collect(self.db, self.now(), settings)
        if settings.mode == "DENEME" and new:
            return [f"[bildirim] deneme modu: {new} mesaj kaydedildi, gönderilmedi (.\\bot.cmd bildirimler)"]
        if settings.mode != "ACIK":
            return []
        sender = self._sender or Telegram(read_credentials(self._env))
        if not sender.recipients:
            raise ValueError("TELEGRAM_CHAT_IDS boş; izinli sohbet yok")
        sent = deliver(self.db, sender, self.now)
        return [f"[bildirim] {sent} mesaj gönderildi"] if sent else []

    def notify(self) -> List[str]:
        """Only the notifications, for an emergency halt."""
        return self._guarded("bildirim", self.notifications)

    def run(self, *, force: bool = False) -> List[str]:
        """Do what is due and return messages in Turkish."""
        return [*self._guarded("haber", lambda: self.news(force=force)), *self.notify()]
