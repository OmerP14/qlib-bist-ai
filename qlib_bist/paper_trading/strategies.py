"""The six parallel portfolios and their frozen configurations.

The rules and their numbers were fixed before any paper result existed. They are
not tuned, and no portfolio is ever chosen for its past return.
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd
import sklearn

from qlib_bist.models.governance import ModelRegistry, Status, population_stability
from qlib_bist.models.panel import compact_panel, input_names, label_name
from qlib_bist.models.portable import export_model, import_model
from qlib_bist.models.regressors import FittedModel, ModelSpec, train
from qlib_bist.risk import limit_weights
from qlib_bist.strategies.decisions import INVESTED

from .market import MarketContext
from .settings import MarketSettings

# Raise this number with any change that alters decisions, orders or fills. Running portfolios then stop and
# ask for a new version, because old and new results must not be mixed.
RULES_VERSION = 1
HORIZON = 20  # sessions that the models look ahead
LIQUID = 25  # shares in the equally weighted portfolios: small accounts cannot buy one share of everything
DRIFT_SESSIONS = 60  # recent sessions that are compared with the training period
MIN_TRAINING_SHARES, MIN_TRAINING_SESSIONS = 20, 750
_NOT_ENOUGH = "Yapay zekâ modeli için veri yetersiz"


@dataclass(frozen=True)
class Strategy:
    """A rule that turns information up to one close into target weights."""

    name: str
    title: str  # shown to the user
    rule: str
    every: int  # sessions between decisions; 0: decide once
    top: int
    model: Optional[ModelSpec] = None


# Model settings were selected on US validation years before 2021; see docs/research/models.md.
STRATEGIES: Tuple[Strategy, ...] = (
    Strategy("al_ve_tut", "Al ve tut", "equal", 0, LIQUID),
    Strategy("esit_agirlik", "Eşit ağırlık", "equal", 21, LIQUID),
    Strategy("momentum", "Momentum (12-1 ay)", "momentum", 21, 10),
    Strategy("hareketli_ortalama", "Hareketli ortalama (200 gün)", "trend", 21, LIQUID),
    Strategy(
        "rastgele_orman",
        "Rastgele Orman (araştırma)",
        "model",
        HORIZON,
        10,
        ModelSpec("random_forest", (("min_samples_leaf", 300),)),
    ),
    Strategy("ridge", "Ridge regresyonu (araştırma)", "model", HORIZON, 10, ModelSpec("ridge", (("alpha", 30_000.0),))),
)
BY_NAME: Mapping[str, Strategy] = {strategy.name: strategy for strategy in STRATEGIES}


class NotEnoughData(ValueError):
    """The data are too small to train a model on."""


class IntegrityError(RuntimeError):
    """A frozen configuration or model file has changed."""


def digest(config: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(config, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def freeze(
    strategy: Strategy, settings: MarketSettings, model_version: Optional[str], model_sha256: Optional[str]
) -> Dict:
    """Return everything that decides how a portfolio behaves."""
    content = {
        "rules": RULES_VERSION,
        "market": settings.market,
        "strategy": asdict(strategy),
        "costs": asdict(settings.costs),
        "risk": asdict(settings.risk),
        "fundamental_filter": settings.fundamental_filter,
        "model_version": model_version,
        "model_sha256": model_sha256,
    }
    return json.loads(json.dumps(content))  # the same form as after reading it back


def train_model(strategy: Strategy, context: MarketContext, folder: Path, registry: ModelRegistry) -> Tuple[str, str]:
    """Train on everything known now, save the model as numbers and return its version and SHA-256."""
    assert strategy.model is not None
    panel = compact_panel(context.data, (HORIZON,))
    known = panel[label_name(HORIZON)].dropna()
    days, shares = (known.index.get_level_values(level).nunique() for level in ("datetime", "instrument"))
    if shares < MIN_TRAINING_SHARES or days < MIN_TRAINING_SESSIONS:
        raise NotEnoughData(
            f"{_NOT_ENOUGH}: {shares} hisse ve {days} seans var; en az {MIN_TRAINING_SHARES} hisse ve "
            f"{MIN_TRAINING_SESSIONS} seans gerekli."
        )
    model = train(strategy.model, panel, label_name(HORIZON), input_names(panel), {"snapshot": context.snapshot})
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{model.version}.json"
    if path.exists():  # the same data and settings give the same model
        path.unlink()
    sha256 = export_model(
        model,
        path,
        market=context.code,
        horizon=HORIZON,
        is_synthetic=context.data.is_synthetic,
        data=context.snapshot,
        libraries={"scikit-learn": sklearn.__version__, "numpy": np.__version__},
        sample=panel.tail(200),
    )
    # The spread of every input in training, to recognise later that the market has moved away from it.
    quantiles = panel[model.inputs].quantile(np.linspace(0, 1, 201))
    reference = {name: values.dropna().tolist() for name, values in quantiles.items()}
    (folder / f"{model.version}.referans.json").write_text(json.dumps(reference), encoding="utf-8")
    if not registry.history(model.version):
        registry.record(model.version, Status.UNVALIDATED, "Kâğıt üzerinde ileriye dönük izleme için eğitildi")
    return model.version, sha256


def model_drift(folder: Path, version: str, context: MarketContext) -> Optional[Tuple[str, float]]:
    """Return the input that moved most since training, with its population stability index, or ``None``."""
    path = folder / f"{version}.referans.json"
    if not path.is_file():
        return None
    reference = json.loads(path.read_text(encoding="utf-8"))
    days = context.panel.index.get_level_values("datetime")
    recent = context.panel[days >= days.unique().sort_values()[-DRIFT_SESSIONS:][0]]
    found = {
        name: population_stability(values, recent[name].to_numpy())
        for name, values in reference.items()
        if name in recent and recent[name].notna().any() and len(values) >= 10
    }
    return max(found.items(), key=lambda item: item[1]) if found else None


def load_model(folder: Path, version: str, sha256: str, context: MarketContext) -> FittedModel:
    """Load a frozen model. It must belong to the same market and the same kind of data."""
    try:
        model, about = import_model(folder / f"{version}.json", sha256=sha256, known_inputs=input_names(context.panel))
    except (OSError, ValueError) as error:
        raise IntegrityError(f"{version} model dosyası okunamadı veya değişmiş") from error
    if (
        model.version != version
        or about["market"] != context.code
        or about["is_synthetic"] != context.data.is_synthetic
    ):
        raise IntegrityError(f"{version} modeli bu pazar veya veri türü için eğitilmemiş")
    return model


@dataclass(frozen=True)
class Proposal:
    """Target weights of one decision with the numbers behind them."""

    weights: Dict[str, float]
    scores: Dict[str, float]
    notes: Dict[str, str]
    excluded: List[str]  # Turkish explanations for shares that were left out


def _figures(values: Mapping[str, float]) -> str:
    if not values:
        return ""
    parts = []
    if "net_income" in values:
        parts.append(f"net kâr {'pozitif' if values['net_income'] > 0 else 'negatif'}")
    for name, title in (("net_margin", "net kâr marjı"), ("return_on_equity", "özkaynak kârlılığı")):
        if name in values:
            parts.append(f"{title} %{values[name] * 100:.1f}".replace(".", ","))
    return "; ".join(parts)


def propose(
    strategy: Strategy,
    settings: MarketSettings,
    context: MarketContext,
    session: date,
    now: datetime,
    blocked: Mapping[str, str],
    model: Optional[FittedModel],
) -> Proposal:
    """Apply the rule to what is known after the close of ``session``."""
    excluded = [text for code, text in sorted(blocked.items())]
    available = [code for code in context.universe(session) if code not in blocked]
    day = pd.Timestamp(session)
    known = context.panel.index.get_level_values("datetime")
    rows = context.panel[known == day].droplevel("datetime") if (known == day).any() else context.panel.iloc[:0]
    scores: Dict[str, float] = {}
    if strategy.rule in ("equal", "trend"):
        # The most traded shares of the last 20 sessions, so that orders are realistic.
        view = context.view(session)
        traded = {code: view.average_volume.get(code, 0.0) * view.price[code] for code in available}
        scores = dict(sorted(traded.items(), key=lambda item: (-item[1], item[0]))[: strategy.top])
        weights = {code: INVESTED / len(scores) for code in scores}
        if strategy.rule == "trend":
            trend = rows["TREND_200"].reindex(list(scores)) if "TREND_200" in rows else pd.Series(dtype=float)
            scores = {code: float(value) for code, value in trend.dropna().items()}
            weights = {code: weight for code, weight in weights.items() if scores.get(code, 0.0) > 0}
    else:
        if strategy.rule == "model":
            if model is None:
                raise IntegrityError("Model yüklenmeden karar verilemez")
            usable = rows[rows.index.isin(available)]
            values = model.predict(usable) if len(usable) else pd.Series(dtype=float)
        else:
            values = rows["MOM_12_1"][rows.index.isin(available)]
        values = values.dropna().sort_index().sort_values(ascending=False, kind="stable")
        scores = {code: float(value) for code, value in values.items()}
        weights = {code: INVESTED / strategy.top for code in list(scores)[: strategy.top]}

    notes = {}
    for code in list(weights):
        figures = context.fundamentals(code, now)
        notes[code] = _figures(figures)
        if settings.fundamental_filter == "pozitif_kar" and not figures.get("net_income", 0.0) > 0:
            excluded.append(f"{code} temel filtre nedeniyle alınmadı: pozitif net kâr bilgisi yok.")
            del weights[code]
    if weights:
        limited = limit_weights(pd.DataFrame([weights]), context.sectors, settings.risk).iloc[0]
        # A share without a sector keeps a small weight here, so that the risk engine rejects it with a reason.
        weights = {
            code: float(limited[code]) or (weights[code] if code not in context.sectors else 0.0) for code in weights
        }
    return Proposal(weights, scores, notes, excluded)
