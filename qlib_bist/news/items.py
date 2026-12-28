"""One news item, checked and cleaned, and the interface of its sources."""

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import List, Protocol, Tuple
from zoneinfo import ZoneInfo

from qlib_bist.data.providers import ProviderTerms

from .text import MAX_BODY, MAX_TITLE, clean, fold

TURKEY = ZoneInfo("Europe/Istanbul")
KINDS = ("HABER", "KAP")
_TOLERANCE = timedelta(minutes=10)  # difference between the clocks of two computers
_MONTHS = ("oca", "sub", "mar", "nis", "may", "haz", "tem", "agu", "eyl", "eki", "kas", "ara")


class NewsError(ValueError):
    """An item or a source that cannot be used, with the reason in Turkish."""


@dataclass(frozen=True)
class NewsItem:
    """A published text. Everything in it was written by somebody else and is only data."""

    source: str
    kind: str  # HABER or KAP
    external_id: str  # identifier at the source
    title: str
    body: str
    url: str
    published_at: datetime
    codes: Tuple[str, ...]  # shares named by the source itself, not guessed
    authorisation: str
    is_synthetic: bool = False

    @property
    def digest(self) -> str:
        content = "\n".join((self.title, self.body, self.published_at.astimezone(timezone.utc).isoformat()))
        return hashlib.sha256(content.encode("utf-8")).hexdigest()


class NewsProvider(Protocol):
    """A source of news. Replacing one means writing a class with these members."""

    @property
    def name(self) -> str: ...

    @property
    def terms(self) -> ProviderTerms: ...

    def fetch(self, now: datetime) -> List[NewsItem]:
        """Return what the source offers at ``now``. Known items may be returned again."""


def local_time(text: str) -> str:
    """Show a stored UTC time as Turkish time."""
    return f"{datetime.fromisoformat(text).astimezone(TURKEY):%d.%m.%Y %H:%M}"


def parse_time(text: str) -> datetime:
    """Read a publication time. Without a zone it is Turkish time.

    A date without a time counts as the end of that day, because the item may
    not be used before it was certainly public.
    """
    text = " ".join(text.split())
    try:
        return datetime.combine(date.fromisoformat(text), time(23, 59, 59), TURKEY)
    except ValueError:
        pass
    named = re.fullmatch(r"(\d{1,2}) (\w{3,8}) (\d{4}) (\d{2}):(\d{2})(?::(\d{2}))?", fold(text))
    try:
        if named and named[2][:3] in _MONTHS:
            month = _MONTHS.index(named[2][:3]) + 1
            numbers = [int(named[n] or 0) for n in (3, 1, 4, 5, 6)]
            return datetime(numbers[0], month, *numbers[1:], tzinfo=TURKEY)  # type: ignore[misc]
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise NewsError(f"tarih okunamadı: {text[:40]!r}") from None
    return moment if moment.tzinfo else moment.replace(tzinfo=TURKEY)


def make_item(
    *,
    source: str,
    kind: str,
    title: str,
    published_at: datetime,
    now: datetime,
    authorisation: str,
    external_id: str = "",
    body: str = "",
    url: str = "",
    codes: Tuple[str, ...] = (),
    is_synthetic: bool = False,
) -> NewsItem:
    """Clean and check the parts of an item. Nothing is guessed: a wrong part is an error."""
    title, body = clean(title, MAX_TITLE), clean(body, MAX_BODY)
    if not title:
        raise NewsError("başlık boş")
    if kind not in KINDS:
        raise NewsError(f"tür {' veya '.join(KINDS)} olmalı")
    if len(authorisation.strip()) < 10:
        raise NewsError("kullanım izni veya kaynağın koşulları yazılmalı")
    if published_at.tzinfo is None:
        raise NewsError("yayın zamanının saat dilimi yok")
    whole_day = published_at.time() == time(23, 59, 59)
    if published_at > now + (timedelta(days=1) if whole_day else _TOLERANCE):
        raise NewsError(f"yayın zamanı gelecekte: {published_at:%Y-%m-%d %H:%M}")
    if published_at.year < 1990:
        raise NewsError("yayın zamanı geçersiz")
    codes = tuple(dict.fromkeys(code.strip().upper() for code in codes if code.strip()))
    if any(not re.fullmatch(r"[A-Z0-9]{1,10}", code) for code in codes):
        raise NewsError("geçersiz hisse kodu")
    url = url.strip()
    if not re.fullmatch(r"https?://[^\s<>\"']{1,1900}", url):
        url = ""  # any other scheme is dropped, for example javascript:
    identifier = clean(external_id, 300)
    if not identifier:
        identifier = hashlib.sha256(f"{fold(title)}|{published_at.isoformat()}".encode("utf-8")).hexdigest()[:32]
    return NewsItem(
        clean(source, 80), kind, identifier, title, body, url, published_at, codes, authorisation.strip(), is_synthetic
    )
