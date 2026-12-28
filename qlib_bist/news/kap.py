"""Announcements of the Public Disclosure Platform (KAP).

There is no connection to KAP yet: MKK's terms for individuals are unknown, and
its interface was not readable without an account, so none is guessed here. A real
connection implements ``KapService`` and passes its terms to ``KapProvider``.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import List, Protocol, Sequence, Tuple

from qlib_bist.data.providers import ProviderTerms

from .items import NewsError, NewsItem, make_item

MKK_TERMS = ProviderTerms(
    provider="KAP (MKK API Portal)",
    terms_url="https://apiportal.mkk.com.tr/",
    checked_on=date(2026, 12, 28),
    automated_access=None,
    local_storage=None,
    redistribution=None,
    commercial_use=None,
    evidence="Koşullar hesap açılmadan okunamadı.",
)
SYNTHETIC_TERMS = ProviderTerms(
    provider="SENTETİK KAP",
    terms_url="docs/research/news.md",
    checked_on=date(2026, 12, 28),
    automated_access=True,
    local_storage=True,
    redistribution=True,
    commercial_use=True,
    evidence="Bu projede uydurulmuş örnek bildirimler",
    cloud_processing=True,
)


@dataclass(frozen=True)
class Disclosure:
    """One announcement in our own words, independent of the fields of any interface."""

    number: str
    codes: Tuple[str, ...]
    subject: str
    text: str
    published_at: datetime  # time at which KAP made it public
    url: str = ""


class KapService(Protocol):
    """Access to announcements, for example through the MKK API Portal."""

    def disclosures(self, since: datetime, until: datetime) -> Sequence[Disclosure]:
        """Return announcements published in the period."""


class KapProvider:
    """Turns announcements into news items after checking the terms."""

    def __init__(self, service: KapService, terms: ProviderTerms, *, is_synthetic: bool = False) -> None:
        self.name, self.terms = terms.provider, terms
        self._service, self._synthetic = service, is_synthetic

    def fetch(self, now: datetime) -> List[NewsItem]:
        self.terms.require_collection_allowed()
        items = []
        for entry in self._service.disclosures(now - timedelta(days=7), now):
            if not entry.codes:
                raise NewsError(f"KAP bildirimi {entry.number[:20]} hisse kodu içermiyor")
            items.append(
                make_item(
                    source=self.name,
                    kind="KAP",
                    external_id=entry.number,
                    title=entry.subject,
                    body=entry.text,
                    url=entry.url,
                    published_at=entry.published_at,
                    codes=entry.codes,
                    authorisation=self.terms.evidence,
                    is_synthetic=self._synthetic,
                    now=now,
                )
            )
        return items


_INVENTED = (
    ("Finansal Rapor", "Şirketimizin dönem net kârı geçen yılın aynı dönemine göre yüzde 18 arttı."),
    ("Kâr Payı Dağıtım İşlemlerine İlişkin Bildirim", "Pay başına brüt 1,10 TL nakit temettü dağıtılacak."),
    ("Yeni İş İlişkisi", "Şirketimiz 45 milyon TL tutarında sipariş aldı."),
    ("Payların Geri Alınmasına İlişkin Bildirim", "Geri alım programı kapsamında 10.000 adet pay alındı."),
    ("Özel Durum Açıklaması (Genel)", "Fabrikamızda çıkan yangın nedeniyle üretim durdu."),
    ("Dava Bildirimi", "Şirketimiz aleyhine tazminat davası açıldı."),
)


class SyntheticKap:
    """Invented announcements for tests and the demo. They say nothing about a real company."""

    def __init__(self, codes: Sequence[str]) -> None:
        self._codes = sorted(codes)

    def disclosures(self, since: datetime, until: datetime) -> List[Disclosure]:
        found = []
        day = since.date()
        while day <= until.date() and self._codes:
            number = day.toordinal()
            subject, text = _INVENTED[number % len(_INVENTED)]
            moment = until.replace(year=day.year, month=day.month, day=day.day, hour=9, minute=30, second=0)
            if since <= moment <= until:
                code = self._codes[number % len(self._codes)]
                found.append(Disclosure(f"SENTETIK-{number}", (code,), f"[SENTETİK] {subject}", text, moment))
            day += timedelta(days=1)
        return found
