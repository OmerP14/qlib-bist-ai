"""Says in Turkish what a data set is good enough for, before anything is trained or started.

Data can be fine for trying the program and still be useless for research. The
limits were fixed before any BIST data existed. Nothing here changes the data.
"""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from qlib_bist.data import MarketData, check_quality, describe_universe, import_dataset
from qlib_bist.models.panel import HISTORY

from .strategies import HORIZON, MIN_TRAINING_SESSIONS, MIN_TRAINING_SHARES
from .updates import without_errors

DEMO, TRAINING, RESEARCH = LEVELS = ("gosterim", "egitim", "arastirma")
LEVEL_TITLES = {
    DEMO: "Teknik gösterim",
    TRAINING: "Temel model eğitimi ve sanal izleme",
    RESEARCH: "Güvenilir nicel araştırma",
}
LEVEL_NOTES = {
    DEMO: "Program bu veriyle çalışır; sonuçları bir şey kanıtlamaz.",
    TRAINING: "Ridge ve Rastgele Orman eğitilebilir. Eğitilebilmek, tahmin gücü olduğunu göstermez.",
    RESEARCH: "Geçmiş sınamaların sonucu ancak bu düzeyde ciddiye alınabilir.",
}
OK, WARNING, MISSING = "TAMAM", "UYARI", "EKSIK"
# A model needs a year of prices before its first example and the end of the horizon after its last one.
SESSIONS_NEEDED = MIN_TRAINING_SESSIONS + HISTORY + HORIZON + 1
RESEARCH_SHARES, RESEARCH_SESSIONS = 100, 2000  # as for the advanced models in ``colab.pipeline``
MAX_MISSING = 0.05  # share of the expected prices
MAX_JUMPING = 0.05  # share of the companies with moves that nothing explains
_INDEX_SIZES = {"XU100": 100}


@dataclass(frozen=True)
class Check:
    """One line of the list. ``level`` is the lowest use that needs it."""

    level: str
    title: str
    state: str
    detail: str


@dataclass(frozen=True)
class Readiness:
    """Everything that was checked."""

    market: str
    is_synthetic: bool
    checks: Tuple[Check, ...]

    def reached(self, level: str) -> bool:
        """Return whether nothing is missing for a use, or for one that needs less."""
        needed = LEVELS[: LEVELS.index(level) + 1]
        return not any(check.state == MISSING for check in self.checks if check.level in needed)

    def missing(self, level: str) -> List[str]:
        needed = LEVELS[: LEVELS.index(level) + 1]
        return [f"{c.title}: {c.detail}" for c in self.checks if c.state == MISSING and c.level in needed]


def check_data(data: MarketData) -> Readiness:
    """Judge a data set without looking at any result."""
    findings = check_quality(data).to_pylist()
    count = Counter(row["check"] for row in findings)
    checks: List[Check] = []

    def add(level: str, title: str, state: str, detail: str) -> None:
        checks.append(Check(level, title, state, detail))

    kinds = {row["instrument_id"]: row["kind"] for row in data.instruments.to_pylist()}
    pairs = list(zip(data.daily_prices["instrument_id"].to_pylist(), data.daily_prices["date"].to_pylist()))
    priced = Counter(day for code, day in pairs if kinds.get(code) == "share")
    shares = {code for code, _ in pairs if kinds.get(code) == "share"}
    period = f"{min(priced)} ile {max(priced)} arası" if priced else "fiyat yok"
    add(DEMO, "Günlük fiyatlar", OK if priced else MISSING, f"{len(shares)} hisse, {len(priced)} seans, {period}.")
    errors = [row for row in findings if row["severity"] == "error"]
    names = ", ".join(sorted({row["check"] for row in errors}))
    add(DEMO, "Zorunlu alanlar ve tutarlılık", MISSING if errors else OK,
        f"{len(errors)} hata: {names}." if errors else "Hata bulunmadı.")  # fmt: skip

    sources = ", ".join(sorted(set(data.provenance["provider"].to_pylist())))
    add(TRAINING, "Gerçek ve izinli kaynak", MISSING if data.is_synthetic else OK,
        "Veri sentetik; öğrenilecek bir şey içermez." if data.is_synthetic
        else f"{sources}. İzin beyanı size aittir; program doğrulayamaz.")  # fmt: skip
    add(TRAINING, "Hisse sayısı", OK if len(shares) >= MIN_TRAINING_SHARES else MISSING,
        f"{len(shares)} hisse var, en az {MIN_TRAINING_SHARES} gerekli.")  # fmt: skip
    wide = sum(number >= MIN_TRAINING_SHARES for number in priced.values())
    add(TRAINING, "Geçmişin uzunluğu", OK if wide >= SESSIONS_NEEDED else MISSING,
        f"En az {MIN_TRAINING_SHARES} hissenin fiyatlı olduğu {wide} seans var, {SESSIONS_NEEDED} gerekli "
        "(yaklaşık dört yıl).")  # fmt: skip
    actions = set(data.corporate_actions["action_type"].to_pylist())
    add(TRAINING, "Kurumsal işlemler", OK if actions else MISSING,
        f"{data.corporate_actions.num_rows} kayıt." if actions
        else "Kayıt yok. Bölünme ve bedelsizler zarar gibi görünür; model yanlış öğrenir.")  # fmt: skip
    jumping = {
        row["subject"] for row in findings if row["check"] in ("unexplained_price_jump", "large_price_move")
    } & shares
    # Beyond a price limit something must be missing. Without limits, such a move can simply have happened.
    many = data.market.has_price_limits and len(jumping) > MAX_JUMPING * len(shares)
    state = OK if not jumping else MISSING if many else WARNING
    note = f"{len(jumping)} hissede olağandışı hareket var; bölünme kaydının eksik olmadığını inceleyin."
    add(TRAINING, "Açıklanamayan fiyat sıçramaları", state, note if jumping else "Yok.")
    absent = count["missing_observation"]
    share = absent / max(1, absent + len(pairs))
    state = OK if not absent else WARNING if share <= MAX_MISSING else MISSING
    written = f"%{100 * share:.2f}".replace(".", ",")
    note = f"{absent} beklenen fiyat yok ({written}); işlem durdurma olabilir."
    add(TRAINING, "Eksik fiyatlar", state, note if absent else "Yok.")
    if count["isolated_price"]:
        add(TRAINING, "Çevresine uymayan fiyatlar", WARNING, f"{count['isolated_price']} fiyat incelenmeli.")

    broad = len(shares) >= RESEARCH_SHARES and len(priced) >= RESEARCH_SESSIONS
    add(RESEARCH, "Kapsam", OK if broad else MISSING,
        f"{len(shares)} hisse ve {len(priced)} seans var; en az {RESEARCH_SHARES} hisse ve {RESEARCH_SESSIONS} seans gerekli "
        "(yaklaşık sekiz yıl).")  # fmt: skip
    add(RESEARCH, "Tarihsel endeks üyeliği", *_membership(data, priced))
    splits = bool(actions & {"split", "bonus_issue", "rights_issue"})
    lacking = [
        name
        for name, there in (("temettü", "cash_dividend" in actions), ("bölünme veya bedelsiz", splits))
        if not there
    ]
    add(RESEARCH, "Temettü ve bölünmelerin tamlığı", MISSING if lacking else WARNING,
        f"Hiç {' ve '.join(lacking)} kaydı yok." if lacking
        else "İki tür de var. Listenin tam olduğunu kaynağınızdan doğrulayın.")  # fmt: skip
    if data.market.has_price_limits:
        unknown = count["limit_unknown"]
        add(RESEARCH, "Pazar ve fiyat sınırı geçmişi", MISSING if unknown else OK,
            f"{unknown} hissede bazı günlerin sınırı bilinmiyor; tavandan alım gerçekçi benzetilemez." if unknown
            else "Her gün için var.")  # fmt: skip
    index = data.market.benchmark
    has_index = any(code == index for code, _ in pairs)
    add(RESEARCH, "Karşılaştırma endeksi", OK if has_index else MISSING,
        f"{index} fiyatları {'var' if has_index else 'yok'}.")  # fmt: skip
    gone = sum(row["valid_to"] is not None for row in data.instruments.to_pylist())
    add(RESEARCH, "İşlem görmeyen eski hisseler", OK if gone else WARNING,
        f"{gone} kayıt." if gone else "Hiç yok; yalnızca bugüne kalan şirketler seçilmiş olabilir.")  # fmt: skip
    return Readiness(data.market.code, data.is_synthetic, tuple(checks))


def _membership(data: MarketData, priced: Counter) -> Tuple[str, str]:
    index = data.market.benchmark
    if index not in set(data.index_membership["index_code"].to_pylist()) or not priced:
        return MISSING, f"{index} üyelik geçmişi yok; sonuçlar bugüne kalan şirketleri kayırır."
    if index not in _INDEX_SIZES:
        return WARNING, f"{index} üye sayısı sabit değil; tamlığı doğrulanamadı."
    told = describe_universe(data, index, min(priced), max(priced), expected_size=_INDEX_SIZES[index])
    if told.problems:
        return MISSING, f"{index} üyelik geçmişi eksik ({'; '.join(told.problems)})."
    return OK, f"{index} için her seansta {_INDEX_SIZES[index]} üye var."


def check_folder(folder: Path) -> Tuple[Readiness, Dict[str, Any]]:
    """Judge a folder as the import would use it, without saving anything. Raises if it cannot be read."""
    data, wrong, _ = without_errors(import_dataset(folder))
    tables = {name: table.num_rows for name, table in data.tables().items() if name != "provenance"}
    return check_data(data), {"tables": tables, "left_out": len(wrong)}


def summary(result: Readiness, *, level: Optional[str] = None) -> List[str]:
    """Return the list as lines of text."""
    lines = [
        f"{'EVET ' if result.reached(name) else 'HAYIR'} {LEVEL_TITLES[name]}"
        for name in LEVELS
        if level in (None, name)
    ]
    return lines + [f"  [{check.state}] {check.title}: {check.detail}" for check in result.checks]
