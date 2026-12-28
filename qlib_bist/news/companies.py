"""Finding the companies that a text is about."""

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .items import NewsItem
from .text import fold

# Names under which well-known companies appear in news. This is no universe and no recommendation, and it is
# not complete: names from the data set and from ``sirketler-BIST.csv`` are added.
BIST_NAMES: Mapping[str, Sequence[str]] = {
    "AKBNK": ("Akbank",),
    "AEFES": ("Anadolu Efes",),
    "ARCLK": ("Arçelik",),
    "ASELS": ("Aselsan",),
    "BIMAS": ("BİM Birleşik Mağazalar",),
    "DOHOL": ("Doğan Holding", "Doğan Şirketler Grubu Holding"),
    "EKGYO": ("Emlak Konut GYO", "Emlak Konut"),
    "ENKAI": ("Enka İnşaat",),
    "EREGL": ("Ereğli Demir Çelik", "Ereğli Demir ve Çelik", "Erdemir"),
    "FROTO": ("Ford Otosan", "Ford Otomotiv Sanayi"),
    "GARAN": ("Garanti BBVA", "Garanti Bankası"),
    "HALKB": ("Halkbank", "Türkiye Halk Bankası"),
    "ISCTR": ("İş Bankası",),
    "KCHOL": ("Koç Holding",),
    "KRDMD": ("Kardemir",),
    "MGROS": ("Migros",),
    "PETKM": ("Petkim",),
    "PGSUS": ("Pegasus Hava Yolları", "Pegasus Hava Taşımacılığı", "Pegasus Havayolları"),
    "SAHOL": ("Sabancı Holding", "Hacı Ömer Sabancı Holding"),
    "SASA": ("Sasa Polyester",),
    "SISE": ("Şişecam", "Şişe Cam"),
    "TAVHL": ("TAV Havalimanları",),
    "TCELL": ("Turkcell",),
    "THYAO": ("Türk Hava Yolları", "THY"),
    "TOASO": ("Tofaş",),
    "TTKOM": ("Türk Telekom", "Türk Telekomünikasyon"),
    "TUPRS": ("Tüpraş",),
    "ULKER": ("Ülker Bisküvi",),
    "VAKBN": ("VakıfBank", "Vakıflar Bankası"),
    "VESBE": ("Vestel Beyaz Eşya",),
    "VESTL": ("Vestel", "Vestel Elektronik"),
    "YKBNK": ("Yapı Kredi", "Yapı ve Kredi Bankası"),
}
# Endings of registered names that news leave out.
_LEGAL = re.compile(
    r"(?: (?:a\.? ?s\.?|t\.? ?a\.? ?[sso]\.?|anonim sirketi|san(?:ayi)?\.?|tic(?:aret)?\.?|ve|inc\.?|corp\.?))+$"
)
_WORD = re.compile(r"[^\W_]+")
_TICKER = re.compile(r"(?<![^\W_])[A-Z][A-Z0-9]{3,5}(?![^\W_])")
_ENCLOSED = re.compile(r"[\[(]([A-Z][A-Z0-9., /]{0,60})[\])]")


@dataclass(frozen=True)
class Match:
    """A company found in an item."""

    code: str
    evidence: str  # KAYNAK: stated by the source, BASLIK or METIN: recognised in the title or the text
    relevance: int  # 1 to 3, for sorting; see ``relevance``


class Directory:
    """Known companies of one market."""

    def __init__(self, names: Mapping[str, Iterable[str]]) -> None:
        self.codes = frozenset(names)
        phrases: Dict[Tuple[str, ...], set] = {}
        for code, aliases in names.items():
            for alias in aliases:
                words = tuple(_WORD.findall(_LEGAL.sub("", fold(alias))))
                if words and len("".join(words)) >= 3:
                    phrases.setdefault(words, set()).add(code)
        self._phrases = phrases
        self._longest = max(map(len, phrases), default=0)

    def find(self, text: str) -> List[str]:
        """Return the codes in the order of their appearance. A name shared by two companies counts for neither."""
        found: List[str] = []
        letters = [c for c in text if c.isalpha()]
        if letters and sum(c.isupper() for c in letters) < 0.6 * len(letters):  # otherwise any word looks like a code
            found += [code for code in _TICKER.findall(text) if code in self.codes]
        for group in _ENCLOSED.findall(text):
            found += [code for code in re.split(r"[ ,/.]+", group) if code in self.codes]
        words = _WORD.findall(fold(text).replace("'", " ' "))
        position = 0
        while position < len(words):
            for length in range(min(self._longest, len(words) - position), 0, -1):  # the longest name wins
                codes = self._phrases.get(tuple(words[position : position + length]))
                if codes:
                    if len(codes) == 1:
                        found.append(next(iter(codes)))
                    position += length
                    break
            else:
                position += 1
        return list(dict.fromkeys(found))

    def match(self, item: NewsItem, *, has_event: bool) -> List[Match]:
        """Return the companies of an item. Codes given by the source replace recognition."""
        if item.codes:
            return [Match(code, "KAYNAK", relevance("KAYNAK", has_event, len(item.codes))) for code in item.codes]
        title = self.find(item.title)
        body = [code for code in self.find(item.body) if code not in title]
        count = len(title) + len(body)
        return [
            *(Match(code, "BASLIK", relevance("BASLIK", has_event, count)) for code in title),
            *(Match(code, "METIN", relevance("METIN", has_event, count)) for code in body),
        ]


def relevance(evidence: str, has_event: bool, companies: int) -> int:
    """Return 3 (subject of an event), 2 or 1 (mentioned). A sorting rule, not a probability."""
    points = (2 if evidence != "METIN" else 1) + int(has_event) - int(companies > 4)
    return min(3, max(1, points))


def read_directory(market: str, folder: Path, listed: Optional[Mapping[str, str]] = None) -> Directory:
    """Combine built-in names, the names in the data set and the user's ``sirketler-<market>.csv``."""
    names: Dict[str, List[str]] = (
        {code: list(aliases) for code, aliases in BIST_NAMES.items()} if market == "BIST" else {}
    )
    for code, name in (listed or {}).items():
        names.setdefault(code, []).append(name)
    path = Path(folder) / f"sirketler-{market}.csv"
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if rows and set(rows[0]) != {"instrument_id", "names"}:
            raise ValueError(f"{path.name}: sütunlar instrument_id,names olmalı (adları | ile ayırın)")
        for row in rows:
            names.setdefault(row["instrument_id"].strip().upper(), []).extend((row["names"] or "").split("|"))
    return Directory(names)
