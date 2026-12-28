"""News feeds (RSS 2.0 and Atom) of publishers whose terms allow it. The only file here that uses the network."""

import re
import xml.etree.ElementTree as ElementTree
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from typing import Any, List, Optional

import requests

from qlib_bist.data.providers import ProviderTerms

from .items import NewsError, NewsItem, make_item, parse_time

_MAX_BYTES, _MAX_ENTRIES = 5 * 1024**2, 500
_TIMEOUT = (5, 15)
_ADDRESS = re.compile(r"https://((?:[a-z0-9-]+\.)+[a-z]{2,})(?:/[^\s]*)?")
# Their terms forbid automated collection without written permission; see docs/data/bist-veri-kaynaklari.md.
_REFUSED = ("kap.org.tr", "borsaistanbul.com", "mkk.com.tr")
_ATOM = "{http://www.w3.org/2005/Atom}"

TCMB_ADDRESS = "https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/Bottom+Menu/Diger/RSS/Basin+Duyurulari"
TCMB_TERMS = ProviderTerms(
    provider="TCMB",
    terms_url="https://www.tcmb.gov.tr/wps/wcm/connect/TR/TCMB+TR/Bottom+Menu/Diger/Kullanim+Sartlari",
    checked_on=date(2026, 12, 28),
    automated_access=True,  # an official feed, published for programs
    local_storage=True,
    redistribution=True,
    commercial_use=False,
    evidence="Sitede yer alan bilgiler, kaynak gösterilmek suretiyle yayımlanabilir; ancak bu bilgilerin ticari "
    "amaçlarla kullanımı TCMB'nin yazılı iznine tabidir.",
)


def check_address(address: str) -> str:
    """Return the address if it is an https address of a named public host that may be read automatically."""
    match = _ADDRESS.fullmatch(address)
    if not match or len(address) > 500:
        raise NewsError("besleme adresi https:// ile başlayan bir alan adı olmalı")
    if any(match[1] == host or match[1].endswith(f".{host}") for host in _REFUSED):
        raise NewsError(f"{match[1]} yazılı izin olmadan otomatik okunamaz")
    return address


def _text(node: ElementTree.Element, *names: str) -> str:
    for name in names:
        found = node.find(name)
        if found is not None and "".join(found.itertext()).strip():
            return "".join(found.itertext()).strip()
    return ""


def _moment(text: str) -> datetime:
    try:
        moment = parsedate_to_datetime(text)
        if moment.tzinfo:
            return moment
    except (TypeError, ValueError, IndexError):
        pass
    return parse_time(text)


def parse_feed(content: bytes, *, source: str, authorisation: str, now: datetime) -> List[NewsItem]:
    """Read a feed. Entries without a usable title or time are left out."""
    if b"<!DOCTYPE" in content[:20_000].upper() or b"<!ENTITY" in content.upper() or b"\x00" in content[:200]:
        raise NewsError("beslemede izin verilmeyen XML tanımları var")
    try:
        root = ElementTree.fromstring(content)
    except (ElementTree.ParseError, ValueError, LookupError):
        raise NewsError("besleme geçerli XML değil") from None
    entries = [*root.iter("item"), *root.iter(f"{_ATOM}entry")][:_MAX_ENTRIES]
    items = []
    for entry in entries:
        link = entry.find(f"{_ATOM}link")
        try:
            items.append(
                make_item(
                    source=source,
                    kind="HABER",
                    title=_text(entry, "title", f"{_ATOM}title"),
                    body=_text(entry, "description", f"{_ATOM}summary", f"{_ATOM}content"),
                    url=_text(entry, "link") or (link.get("href", "") if link is not None else ""),
                    external_id=_text(entry, "guid", f"{_ATOM}id"),
                    published_at=_moment(_text(entry, "pubDate", f"{_ATOM}published", f"{_ATOM}updated")),
                    authorisation=authorisation,
                    now=now,
                )
            )
        except NewsError:
            continue
    if entries and not items:
        raise NewsError("beslemedeki hiçbir kayıt okunamadı")
    return items


class FeedProvider:
    """One feed."""

    def __init__(self, terms: ProviderTerms, address: str, *, session: Optional[Any] = None) -> None:
        self.name, self.terms, self._address = terms.provider, terms, check_address(address)
        self._session = session or requests.Session()

    def fetch(self, now: datetime) -> List[NewsItem]:
        self.terms.require_collection_allowed()
        headers = {"User-Agent": "personal-research-client/1.0", "Accept": "application/atom+xml, application/xml"}
        try:
            with self._session.get(
                self._address, headers=headers, timeout=_TIMEOUT, stream=True, allow_redirects=False
            ) as answer:
                if answer.status_code != 200:
                    raise NewsError(f"kaynak {answer.status_code} yanıtı verdi")
                content = answer.raw.read(_MAX_BYTES + 1, decode_content=True)
        except requests.RequestException as error:
            raise NewsError(f"kaynağa ulaşılamadı ({type(error).__name__})") from None
        if len(content) > _MAX_BYTES:
            raise NewsError("besleme çok büyük")
        return parse_feed(content, source=self.name, authorisation=self.terms.evidence, now=now)
