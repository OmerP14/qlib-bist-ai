"""Event classes and sentiment of Turkish announcements, from written rules.

The result names the words that decided it. There is no confidence figure: the
rules are not calibrated. How often they are right is measured in ``evaluation``.
Sentiment means the usual reading for shareholders, not an expected price move.
"""

import re
from dataclasses import dataclass
from typing import Dict, List, Mapping, Sequence, Tuple

from .text import fold

RULES = "kurallar-1"  # change it with every change of the rules
OTHER = "DIGER"
EVENTS: Mapping[str, str] = {
    "FINANSAL_SONUC": "finansal sonuç",
    "TEMETTU": "temettü",
    "SERMAYE_ARTIRIMI": "sermaye artırımı",
    "PAY_GERI_ALIM": "pay geri alımı",
    "YENI_SOZLESME": "yeni sözleşme",
    "YATIRIM": "yatırım",
    "BIRLESME_DEVRALMA": "birleşme ve devralma",
    "YONETIM_DEGISIKLIGI": "yönetim değişikliği",
    "DUZENLEYICI_KARAR": "düzenleyici karar",
    "HUKUKI_SUREC": "hukuki süreç",
    "BORC_FINANSMAN": "borç ve finansman",
    "RISK_ACIKLAMASI": "önemli risk açıklaması",
    OTHER: "diğer",
}
SENTIMENTS: Mapping[str, str] = {"OLUMLU": "olumlu", "NOTR": "nötr", "OLUMSUZ": "olumsuz"}

# Patterns apply to folded text: lower case, without Turkish letters. "kar pay" is a dividend, not a profit.
_PROFIT = r"\bkar(?:i|ini|ina|inin|la|dan|lilik\w*|liligi\w*)?\b(?! ?(?:pay|dagit))"
_EVENTS: Mapping[str, Sequence[Tuple[int, str]]] = {
    "FINANSAL_SONUC": (
        (4, r"\bfinansal (?:rapor|tablo|sonuc)"),
        (4, r"\bbilanco"),
        (3, r"\bnet (?:donem )?(?:kar\b|kari|zarar)"),
        (3, r"\bfavok\b"),
        (3, r"\b(?:ciro|hasilat|satis gelir)"),
        (3, _PROFIT),
        (3, r"\bzarar(?:i|ini|a|dan)?\b"),
        (1, r"\bceyre[kg]"),
    ),
    "TEMETTU": ((6, r"\btemettu"), (6, r"\bkar ?pay"), (6, r"\bkar dagit")),
    "SERMAYE_ARTIRIMI": (
        (6, r"\bsermaye\w* artir"),
        (5, r"\bbedel(?:siz|li)\b"),
        (4, r"\b(?:kayitli|cikarilmis) sermaye"),
        (4, r"\b(?:yeni pay alma|ruchan) hak"),
    ),
    "PAY_GERI_ALIM": (
        (7, r"\b(?:pay|hisse)\w*(?: \w+){0,2} geri al"),
        (7, r"\bgeri al\w*(?: \w+){0,2} (?:pay|hisse)"),
        (6, r"\bgeri alim\w* program"),
        (5, r"\bkendi pay"),
    ),
    "YENI_SOZLESME": (
        (4, r"\bihale"),
        (4, r"\bsiparis"),
        (3, r"(?<!esas )(?<!devir )(?<!devri )\bsozlesme"),
        (2, r"\btedarik"),
        (1, r"\banlasma"),
    ),
    "YATIRIM": (
        (4, r"\byatirim(?:i|a|ini|ina|inin|lar\w*)?\b"),
        (3, r"\btesvik belge"),
        (3, r"\b(?:uretim hat|kapasite)"),
        (3, r"\bdevreye al"),
        (2, r"\b(?:fabrika|tesis|santral|depo|proje)"),
    ),
    "BIRLESME_DEVRALMA": (
        (6, r"\bbirles(?:me|ti|iyor|ecek)"),
        (6, r"\bdevral"),
        (5, r"\bsatin al"),
        (6, r"\b(?:hisse|pay) (?:devir|devri)"),
        (4, r"\bpaylar\w*(?: \w+){0,3} (?:satis|satti|devr)"),
        (2, r"\b(?:istirak|bagli ortak)"),
    ),
    "YONETIM_DEGISIKLIGI": (
        (4, r"\b(?:genel mudur|ceo\b|direktor|icra kurulu)"),
        (4, r"\byonetim kurulu (?:uye|baskan)"),
        (4, r"\bistifa"),
        (3, r"\batan(?:di|mis|masi)|\batama"),
        (2, r"\bgorev(?:inden|den|ine|e)\b"),
    ),
    "DUZENLEYICI_KARAR": (
        (5, r"\b(?:rekabet kurul|epdk|bddk|kvkk)"),
        (5, r"\bidari para ceza"),
        (3, r"\bsorusturma"),
        (3, r"\b(?:teblig|yonetmelik)"),
        (3, r"\b(?:lisans|ruhsat)"),
        (3, r"\bhalka arz"),
        (4, r"\b(?:politika faiz|faiz oran|zorunlu karsilik)"),
        (3, r"\b(?:brut takas|tedbir|islem sirasi)"),
        (2, r"\bspk\b"),
    ),
    "HUKUKI_SUREC": (
        (6, r"\bdava"),
        (6, r"\b(?:iflas|konkordato|haciz|icra takib)"),
        (4, r"\b(?:mahkeme|yargitay|danistay|temyiz)"),
        (2, r"\btazminat"),
    ),
    "BORC_FINANSMAN": (
        (6, r"\b(?:bono|tahvil|kira sertifika|sukuk|borclanma arac)"),
        (5, r"\btemerru[td]"),
        (4, r"\bkredi"),
        (4, r"\b(?:derecelendirme|kupon)"),
        (3, r"\b(?:finansman|refinansman)\b"),
        (3, r"\bborc"),
    ),
    "RISK_ACIKLAMASI": (
        (8, r"\b(?:yangin|patlama|deprem|sel bask|su baskin)"),
        (8, r"\b(?:grev|lokavt|is birak)"),
        (8, r"\b(?:siber|veri ihlal|veri sizin)"),
        (8, r"\b(?:onemli belirsizlik|sureklilig)"),
        (7, r"\b(?:uretim|faaliyet)\w*(?: \w+){0,2} (?:dur(?:du|mus|dur)|ara ver|aksa)"),
        (4, r"\b(?:is kazasi|mucbir sebep|hasar)"),
    ),
}
_THRESHOLD = 3  # a single weak hint is not enough for a class

_UP = r"(?:art(?:ti|ar|is|mis)|artir(?:di|mis)|yuksel|buyu|katla|ikiye|zirve)"
_DOWN = r"(?:azal|dus(?:tu|us|er|mus|ur)|geril|daral|eri(?:di|mis)|kucul)"
_GOOD = rf"(?:{_PROFIT}|\b(?:ciro|hasilat|gelir|favok|satis|ihracat|marj|talep)\w*)"
_BAD = r"\b(?:zarar|borc|gider|maliyet)\w*"
_GAP = r"(?:\W+[\w%,.']+){0,8}?\W+"
_SENTIMENT: Sequence[Tuple[int, str]] = (
    (2, rf"{_GOOD}{_GAP}{_UP}"),
    (2, rf"{_BAD}{_GAP}{_DOWN}"),
    (-2, rf"{_GOOD}{_GAP}{_DOWN}"),
    (-2, rf"{_BAD}{_GAP}{_UP}"),
    (2, r"\brekor"),
    (2, r"\bbeklenti\w* (?:uzerinde|asti)"),
    (-2, r"\bbeklenti\w* alt"),
    (2, r"\b(?:ihale|dava)\w*(?: \w+){0,3} kazan"),
    (2, r"(?<!devir )(?<!devri )\bsozlesme\w*(?: \w+){0,2} imzala"),
    (2, r"\bsiparis\w*(?: \w+){0,2} al(?:di|mis|indi)"),
    (2, r"\bbedelsiz"),
    (2, r"\b(?:temettu|kar payi?)\w*(?: \w+){0,3} (?:dagitacak|dagitilacak|ode|teklif)"),
    (2, r"\bgeri alim\w*(?: \w+){0,2} basla"),
    (2, r"\bkendi pay\w* al"),
    (2, r"\byatirim\w*(?: \w+){0,2} basl"),
    (2, r"\b(?:devreye al|uretime gec|tesvik belge)"),
    (2, r"\b(?:onayladi|onaylandi|onay al)"),
    (4, r"\bceza(?: \w+)? (?:vermeden|verilmeden|verilmedi|uygulanmadi)"),
    (3, r"\b(?:vadesinden once|erken) (?:kapat|ode)"),
    (2, r"\blehine\b"),
    (3, r"\bnot\w* (?:yukselt|artir)"),
    (-2, r"\bzarar (?:acikla|et|bildir|yaz)"),
    (-3, r"\b(?:iptal|vazgec|feshe[dt]|fesih|reddet|reddedil|sonucsuz|askiya al)"),
    (-3, r"\b(?:ertele|sonlandir|durdur)"),
    (-2, r"\bbedelli\b"),
    (-2, r"\bceza"),
    (-2, r"\bsorusturma (?:ac|basla)"),
    (-2, r"\baleyh"),
    (-1, r"\bdava\w* ac"),
    (-3, r"\b(?:iflas|konkordato|haciz|temerru[td])"),
    (-3, r"\b(?:yapama|odeyeme|yapilama|karsilayama)"),
    (-4, r"\b(?:dagitilma(?:ma|ya|di)|dagitma(?:ma|ya|di)|odenme(?:me|ye|di))"),
    (-3, r"\b(?:yangin|patlama|sel bask|su baskin|grev|is birak|siber|veri ihlal|onemli belirsizlik)"),
    (-2, r"\b(?:uretim|faaliyet)\w*(?: \w+){0,2} (?:dur(?:du|mus)|ara ver|aksa)"),
    (-3, r"\bnot\w* dusur"),
)
_COMPILED = {event: [(weight, re.compile(text)) for weight, text in rules] for event, rules in _EVENTS.items()}
_FEELING = [(weight, re.compile(text)) for weight, text in _SENTIMENT]


@dataclass(frozen=True)
class Analysis:
    """What the rules found in one text."""

    event: str  # main class, a key of ``EVENTS``
    events: Tuple[str, ...]  # every class with enough evidence, the strongest first
    sentiment: str  # a key of ``SENTIMENTS``
    evidence: Tuple[str, ...]  # words of the text that decided the result
    rules: str = RULES


def analyse(title: str, body: str = "") -> Analysis:
    """Classify one announcement. The title counts twice because it states the subject."""
    parts = [(2, fold(title)), (1, fold(body))]
    points: Dict[str, int] = {}
    evidence: List[str] = []
    for event, rules in _COMPILED.items():
        for weight, pattern in rules:
            for factor, text in parts:
                match = pattern.search(text)
                if match:
                    points[event] = points.get(event, 0) + weight * factor
                    evidence.append(match.group().strip())
    found = sorted((e for e in points if points[e] >= 2 * _THRESHOLD), key=lambda e: -points[e])
    feeling = 0
    for weight, pattern in _FEELING:
        for factor, text in parts:
            match = pattern.search(text)
            if match:
                feeling += weight * factor
                evidence.append(match.group().strip())
    sentiment = "OLUMLU" if feeling > 0 else "OLUMSUZ" if feeling < 0 else "NOTR"
    unique = tuple(dict.fromkeys(text[:60] for text in evidence))
    return Analysis(found[0] if found else OTHER, tuple(found), sentiment, unique[:12])
