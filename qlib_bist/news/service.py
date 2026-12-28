"""Collects news from the configured sources. A failing source never stops anything else."""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Mapping, Sequence, Tuple

from qlib_bist.data.providers import ProviderTerms
from qlib_bist.paper_trading.database import Database, stamp

from .companies import Directory
from .items import NewsProvider
from .rss import TCMB_ADDRESS, TCMB_TERMS, FeedProvider, check_address
from .store import label_missing, save

_LOG = logging.getLogger(__name__)
_LONGEST_PAUSE = timedelta(hours=24)


@dataclass(frozen=True)
class NewsSettings:
    """The section ``[haber]`` of ``ayarlar.toml``. Without it, nothing is downloaded."""

    tcmb: bool = False
    feeds: Tuple[Tuple[ProviderTerms, str], ...] = ()
    minutes: int = 60


def news_settings(entries: Mapping[str, Any]) -> NewsSettings:
    unknown = set(entries) - {"tcmb", "rss", "dakika"}
    if unknown:
        raise ValueError(f"[haber] bölümünde bilinmeyen ayar: {', '.join(sorted(unknown))}")
    tcmb, minutes = entries.get("tcmb", False), entries.get("dakika", 60)
    if type(tcmb) is not bool or type(minutes) is not int or minutes < 30:
        raise ValueError("[haber]: tcmb true/false, dakika en az 30 olan bir tam sayı olmalı")
    feeds = []
    for feed in entries.get("rss", []):
        if set(feed) != {"ad", "adres", "izin", "kontrol"} or type(feed["kontrol"]) is not date:
            raise ValueError("[[haber.rss]]: ad, adres, izin ve kontrol (koşulları okuduğunuz gün) yazılmalı")
        if len(feed["izin"].strip()) < 20:
            raise ValueError(f"[[haber.rss]] {feed['ad']}: izin alanına yayıncının izin veren cümlesini yazın")
        terms = ProviderTerms(feed["ad"], feed["adres"], feed["kontrol"], True, True, None, None, feed["izin"])
        feeds.append((terms, check_address(feed["adres"])))
    names = [terms.provider for terms, _ in feeds]
    if len(set(names)) != len(names) or TCMB_TERMS.provider in names:
        raise ValueError("[[haber.rss]]: her kaynağın adı farklı olmalı")
    return NewsSettings(tcmb, tuple(feeds), minutes)


def providers(settings: NewsSettings) -> List[NewsProvider]:
    feeds = [(TCMB_TERMS, TCMB_ADDRESS)] if settings.tcmb else []
    return [FeedProvider(terms, address) for terms, address in (*feeds, *settings.feeds)]


def refresh(
    db: Database,
    sources: Sequence[NewsProvider],
    directory: Directory,
    now: Callable[[], datetime],
    *,
    minutes: int = 60,
    market: str = "BIST",
    force: bool = False,
) -> List[str]:
    """Ask every source that is due. After a failure the pause doubles, up to a day."""
    messages = []
    label_missing(db, now())
    for source in sources:
        entry = db.one("SELECT * FROM news_sources WHERE source = ?", [source.name])
        if entry and not force and stamp(now()) < entry["next_at"]:
            continue
        failures = entry["failures"] if entry else 0
        try:
            source.terms.require_collection_allowed()
            counts = save(db, source.fetch(now()), directory, market, now())
            status, failures = "TAMAM", 0
            detail = f"{counts['new']} yeni, {counts['copies']} kopya, {counts['known']} bilinen kayıt"
        except Exception as problem:  # news are optional; whatever goes wrong here must stay here
            _LOG.warning("news source %s failed: %s", source.name, type(problem).__name__)
            status, failures = "HATA", failures + 1
            detail = f"{type(problem).__name__}: {problem}"[:300]
        pause = min(_LONGEST_PAUSE, timedelta(minutes=minutes) * 2 ** min(failures, 10))
        values = [source.name, status, detail, failures, stamp(now()), stamp(now() + pause)]
        db.run(
            """INSERT INTO news_sources (source, status, detail, failures, checked_at, next_at) VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (source) DO UPDATE SET status = excluded.status, detail = excluded.detail,
               failures = excluded.failures, checked_at = excluded.checked_at, next_at = excluded.next_at""",
            values,
        )
        messages.append(f"[haber] {source.name}: {detail}")
    return messages


def source_states(db: Database) -> List[Dict[str, Any]]:
    return db.rows("SELECT * FROM news_sources ORDER BY source")
