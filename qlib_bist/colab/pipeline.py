"""Steps of the master notebook, built from the same functions as the single notebooks.

Texts for the user are in Turkish.
"""

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import pandas as pd

from qlib_bist.backtesting import ASSUMPTIONS, information_coefficients, market_history
from qlib_bist.data import MarketData
from qlib_bist.models.evaluation import compare_strategies
from qlib_bist.models.governance import EligibilityReport, Evidence, assess
from qlib_bist.models.panel import input_names, label_name
from qlib_bist.models.portable import export_model, import_model
from qlib_bist.models.regressors import CANDIDATES, FittedModel, ModelSpec, excess

from .workspace import Workspace, environment

STEPS = (
    "Ortam hazırlığı",
    "Donanım tespiti",
    "Veri alma",
    "Veri doğrulama",
    "Özellik hesaplama",
    "Model seçimi",
    "Eğitim",
    "İleri yürüyen doğrulama",
    "Performans değerlendirmesi",
    "Güvenli model aktarımı",
)
MIN_SHARES, MIN_SESSIONS = 20, 750  # below this, no model is trained
ADVANCED_SHARES, ADVANCED_SESSIONS = 100, 2000
_TRAINING_YEARS = 2  # before the first year that is predicted


def _available_memory() -> str:
    """Return free and total memory of a Linux machine such as Colab."""
    path = Path("/proc/meminfo")
    if not path.is_file():
        return "bilinmiyor"
    values = dict(line.split(":", 1) for line in path.read_text(encoding="ascii").splitlines() if ":" in line)
    free, total = (int(values[name].split()[0]) / 1024**2 for name in ("MemAvailable", "MemTotal"))
    return f"{free:.1f}/{total:.1f} GB boş"


@dataclass
class Progress:
    """Prints which of the ten steps is running, the time used and what is left of the machine."""

    started: float = field(default_factory=time.monotonic)

    def step(self, number: int) -> None:
        minutes = (time.monotonic() - self.started) / 60
        disk = environment()["free_disk_gb"]
        print(
            f"[{number}/{len(STEPS)}] {STEPS[number - 1]} | geçen {minutes:.1f} dk | bellek {_available_memory()} | disk {disk} GB boş"
        )


def hardware() -> str:
    """Choose the device. Every step works on the CPU; a GPU only helps the optional sequence models."""
    machine = environment()
    missing = [name for name, version in machine["libraries"].items() if version == "yok"]
    if missing:
        raise RuntimeError(f"Eksik paketler: {', '.join(missing)}. Güncel bir çalışma zamanı seçin.")
    if machine["free_disk_gb"] < 2:
        print("UYARI: Boş disk alanı 2 GB'nin altında.")
    if machine["memory_gb"] and machine["memory_gb"] < 6:
        print("UYARI: Bellek 6 GB'nin altında; büyük veri setleri sığmayabilir.")
    device = "GPU" if machine["gpu"] else "CPU"
    print(
        f"Python {machine['python']}, {machine['cpus']} çekirdek, aygıt: {device}. Temel modeller her zaman CPU kullanır."
    )
    return device


def data_warnings(work: Workspace) -> List[str]:
    """Return what the data do not allow to conclude. Errors in the data stop the run."""
    findings = work.quality()
    errors = findings[findings["severity"] == "error"]
    if len(errors):
        raise ValueError(f"Veride hata var, model eğitilmez: {sorted(set(errors['check']))}")
    texts = {
        "no_index_membership": "Endeks üyeliği geçmişi yok: sonuçlar hayatta kalma yanlılığı taşır.",
        "no_corporate_actions": "Kurumsal işlem kaydı yok: bölünme ve temettüler zarar gibi görünür.",
        "missing_observation": "Bazı seanslarda fiyat eksik.",
        "unexplained_price_jump": "Açıklanamayan fiyat sıçramaları var; bölünme kaydı eksik olabilir.",
        "isolated_price": "Çevresine uymayan tek fiyatlar var; kaynak hatası olabilir.",
        "limit_unknown": "Bazı günler için fiyat sınırı bilinmiyor.",
    }
    return [texts.get(name, f"Uyarı: {name}") for name in sorted(set(findings["check"]))]


@dataclass(frozen=True)
class Adequacy:
    """Which models the data are large and complete enough for."""

    basic: bool
    advanced: bool
    reasons: Tuple[str, ...]


def adequacy(data: MarketData, panel: pd.DataFrame, horizon: int) -> Adequacy:
    """Decide before any result is seen."""
    known = panel[label_name(horizon)].dropna().index
    shares, days = (known.get_level_values(level).nunique() for level in ("instrument", "datetime"))
    reasons = []
    if shares < MIN_SHARES or days < MIN_SESSIONS:
        reasons.append(f"{shares} hisse ve {days} gün var; en az {MIN_SHARES} hisse ve {MIN_SESSIONS} gün gerekli.")
    if not data.is_synthetic and not data.corporate_actions.num_rows:
        reasons.append("Kurumsal işlem kaydı yok; bölünmeler zarar gibi görünür, model eğitilmez.")
    basic = not reasons
    if data.is_synthetic:
        reasons.append("Sentetik veride öğrenilecek bir şey yok; gelişmiş modeller kapalı.")
    if shares < ADVANCED_SHARES or days < ADVANCED_SESSIONS:
        reasons.append(f"Gelişmiş modeller için {ADVANCED_SHARES} hisse ve {ADVANCED_SESSIONS} gün gerekli.")
    if not data.index_membership.num_rows:
        reasons.append("Gelişmiş modeller için tarihsel endeks üyeliği gerekli.")
    return Adequacy(basic, not reasons, tuple(reasons))


def plan_years(panel: pd.DataFrame, horizon: int) -> Tuple[List[int], List[int]]:
    """Split the years into earlier ones for choosing a model and later ones for testing it. Never at random."""
    days = panel[label_name(horizon)].dropna().index.get_level_values("datetime")
    counts = pd.Series(days.unique().year).value_counts()
    full = sorted(int(year) for year, count in counts.items() if count >= 200)
    usable = full[_TRAINING_YEARS:]
    if len(usable) < 2:
        raise ValueError(f"En az {_TRAINING_YEARS + 2} tam yıl gerekli; {len(full)} yıl var.")
    middle = len(usable) // 2
    return usable[:middle], usable[middle:]


def choose_model(
    work: Workspace, panel: pd.DataFrame, horizon: int, years: Sequence[int]
) -> Tuple[ModelSpec, pd.DataFrame]:
    """Compare the fixed candidates in the validation years only and return the one with the best ranking."""
    table = work.compare(CANDIDATES, panel, horizon, years)
    return CANDIDATES[int(table["rank_ic"].to_numpy().argmax())], table


def yearly(predictions: pd.Series, panel: pd.DataFrame, horizon: int) -> pd.DataFrame:
    """Return the information coefficients of every single year."""
    outcome = excess(panel[label_name(horizon)])
    years = predictions.index.get_level_values("datetime").year
    rows = [
        {"yıl": int(year), **information_coefficients(predictions[years == year], outcome, horizon)}
        for year in sorted(set(years))
    ]
    return pd.DataFrame(rows).set_index("yıl")


def scorecard(data: MarketData, panel: pd.DataFrame, predictions: pd.Series, name: str) -> pd.DataFrame:
    """Simulate portfolios with costs and return them next to the simple rules."""
    assumptions = ASSUMPTIONS[data.market.code]
    print(
        f"Başlangıç {assumptions.capital:,.0f} {assumptions.currency}; komisyon {assumptions.commission:.3%}, "
        f"kayma {assumptions.slippage:.3%} (varsayım, doğrulanmış tarife değil)"
    )
    rows = compare_strategies(market_history(data), panel, pd.DataFrame({name: predictions}), assumptions)
    return pd.DataFrame(rows).set_index("name")


def eligibility(
    predictions: pd.Series, panel: pd.DataFrame, horizon: int, card: pd.DataFrame, name: str, trials: int
) -> EligibilityReport:
    """Check the model against the fixed requirements. What cannot be measured here counts as not met."""
    figures = information_coefficients(predictions, excess(panel[label_name(horizon)]), horizon)
    model, equal = card.loc[name], card.loc["equal weight, monthly"]
    evidence = Evidence(
        unbiased_real_data=False,  # synthetic, or without a check of the historical membership
        holdout_sessions=int(figures["days"]),
        holdout_untouched=False,  # the period has now been seen
        rank_ic_t=figures["rank_ic_t"],
        trials=trials,
        excess_low=float(model["excess_low_vs_equal"]),
        includes_costs=True,
        sharpe=float(model["sharpe"]),
        benchmark_sharpe=float(equal["sharpe"]),
        positive_period_share=float((yearly(predictions, panel, horizon)["rank_ic"] > 0).mean()),
    )
    return assess(name, evidence)


def export_checked(
    work: Workspace, model: FittedModel, panel: pd.DataFrame, horizon: int, folder: str = "."
) -> Tuple[Path, str]:
    """Write the model as numbers, read it back, compare the predictions and return the file and its SHA-256."""
    data, sample = work.data(), panel.tail(2000)
    path = Path(folder) / f"{model.version}.json"
    path.unlink(missing_ok=True)  # a copy written earlier in this session
    libraries: Mapping[str, Any] = environment()["libraries"]
    sha256 = export_model(
        model,
        path,
        market=data.market.code,
        horizon=horizon,
        is_synthetic=data.is_synthetic,
        data=work.digest,
        libraries=libraries,
        sample=sample,
    )
    copy, _ = import_model(path, sha256=sha256, known_inputs=input_names(panel))
    difference = (copy.predict(sample) - model.predict(sample)).abs().max()
    print(f"Model: {model.version}, {path.stat().st_size / 1024:.0f} KB, geri okuma farkı {difference:.1e}")
    print(f"Eğitimde kullanılan son gün: {model.trained_until.date()}\nDurum: UNVALIDATED\nSHA-256: {sha256}")
    return path, sha256


def summary(work: Workspace, years: Sequence[int], report: EligibilityReport) -> Dict[str, Any]:
    """Return the conclusion with its warnings, as plain values."""
    return {
        "uyarı": work.notice(years),
        "durum": "VALIDATED için uygun" if report.eligible else "UNVALIDATED",
        "karşılanmayan koşullar": report.missing,
    }
