"""One research report per share: separate components, their sources and what is missing.

There is deliberately no combined score. BUY, HOLD and SELL come only from a
model of the paper portfolios; news, sentiment and key figures are shown next to
it and never change it. ``to_dict`` is the interface for other programs.
"""

import math
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from qlib_bist.fundamentals import compute_metrics
from qlib_bist.models.governance import ModelRegistry
from qlib_bist.models.signals import make_signals
from qlib_bist.news.classify import EVENTS, SENTIMENTS
from qlib_bist.news.items import local_time
from qlib_bist.news.store import known_news
from qlib_bist.paper_trading.clock import MarketClock
from qlib_bist.paper_trading.database import Database, stamp
from qlib_bist.paper_trading.engine import ALL, active_portfolios
from qlib_bist.paper_trading.market import MarketContext
from qlib_bist.paper_trading.reports import number, percent, prospective
from qlib_bist.paper_trading.settings import MarketSettings
from qlib_bist.paper_trading.strategies import BY_NAME, HORIZON, load_model

SCHEMA = 1  # raise it when the meaning of a field changes
INSUFFICIENT_DATA, NO_SIGNAL = "INSUFFICIENT_DATA", "NO_SIGNAL"
CLASSES = ("BUY", "HOLD", "SELL", NO_SIGNAL, INSUFFICIENT_DATA)
DISCLAIMER = "Araştırma çıktısıdır, yatırım tavsiyesi değildir. Gerçek emir için kullanmayın."
_MIN_SESSIONS = 60
_CONCERNS = ("HUKUKI_SUREC", "RISK_ACIKLAMASI", "DUZENLEYICI_KARAR")
_FIGURES = (
    "revenue",
    "revenue_growth",
    "net_income",
    "earnings_growth",
    "net_margin",
    "return_on_equity",
    "debt_to_equity",
)


@dataclass(frozen=True)
class StockReport:
    """What was known about one share at ``created_at``."""

    symbol: str
    market: str
    created_at: str
    price_session: Optional[str]
    classification: str  # one of ``CLASSES``
    reason: str
    technical: Dict[str, float] = field(default_factory=dict)
    fundamental: Dict[str, float] = field(default_factory=dict)
    models: List[Dict[str, Any]] = field(default_factory=list)
    news: List[Dict[str, Any]] = field(default_factory=list)
    sentiment: Dict[str, int] = field(default_factory=dict)
    portfolio: List[Dict[str, Any]] = field(default_factory=list)
    data_quality: List[str] = field(default_factory=list)
    risks: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    disclaimer: str = DISCLAIMER
    schema: int = SCHEMA

    def to_dict(self) -> Dict[str, Any]:
        """Return plain values, ready for JSON."""
        return asdict(self)


def _technical(context: MarketContext, symbol: str) -> Dict[str, float]:
    """Describe the price history. Prices are adjusted for splits and bonus issues, not for dividends."""
    h = context.history
    close = (h.close * h.share_ratio.cumprod())[symbol].dropna()
    daily = close.pct_change(fill_method=None)
    found = {"close": float(h.close[symbol].dropna().iloc[-1]), "sessions": float(len(close))}
    for days in (1, 5, 20, 60, 250):
        if len(close) > days:
            found[f"return_{days}"] = float(close.iloc[-1] / close.iloc[-1 - days] - 1)
    if len(close) >= 200:
        found["distance_to_average_200"] = float(close.iloc[-1] / close.iloc[-200:].mean() - 1)
    if len(close) >= 250:
        found["distance_to_high_250"] = float(close.iloc[-1] / close.iloc[-250:].max() - 1)
    if len(close) > 20:
        found["yearly_volatility_20"] = float(daily.iloc[-20:].std() * math.sqrt(252))
    return {name: value for name, value in found.items() if np.isfinite(value)}


def _models(
    db: Database,
    context: MarketContext,
    symbol: str,
    now: datetime,
    folder: Path,
    registry: ModelRegistry,
    r: Dict[str, Any],
) -> None:
    session = context.last_session
    days = context.panel.index.get_level_values("datetime")
    universe = [code for code in context.universe(session)]
    rows = context.panel[
        (days == pd.Timestamp(session)) & context.panel.index.get_level_values("instrument").isin(universe)
    ]
    first = context.history.close.index[-min(20, len(context.history.close))]
    findings = context.jumps_since(first, session)
    for portfolio in active_portfolios(db, context.code):
        version, strategy = portfolio["model_version"], BY_NAME[portfolio["name"]]
        if not version:
            continue
        progress = prospective(db, portfolio, None)
        evidence = f"{progress['sessions']}/{progress['required_sessions']} ileriye dönük seans; kanıt yetersiz"
        try:
            model = load_model(folder / "modeller", version, portfolio["model_sha256"], context)
            signals = make_signals(
                model,
                rows,
                market=context.code,
                horizon=HORIZON,
                evidence=evidence,
                top=min(strategy.top, len(rows) // 2),
                today=now.date(),
                findings=findings,
                status=registry.status(version),
            )
        except (ValueError, RuntimeError) as problem:
            r["missing"].append(f"{strategy.title}: sinyal üretilemedi ({problem})")
            continue
        own = [signal for signal in signals if signal.symbol == symbol]
        if own:
            r["models"].append({"strategy": strategy.title, **asdict(own[0])})
        else:
            r["missing"].append(f"{strategy.title}: hisse modelin listesinde yok")


def _portfolio(db: Database, context: MarketContext, symbol: str, settings: MarketSettings, r: Dict[str, Any]) -> None:
    view = context.view(context.last_session)
    sector = context.sectors.get(symbol)
    if sector is None:
        r["risks"].append("Sektörü bilinmiyor; risk motoru bu hisseyi almaz.")
    for portfolio in active_portfolios(db, context.code):
        held = db.rows("SELECT instrument, shares FROM positions WHERE portfolio_id = ?", [portfolio["id"]])
        last = db.one(
            "SELECT value FROM valuations WHERE portfolio_id = ? ORDER BY session DESC LIMIT 1", [portfolio["id"]]
        )
        if not last or symbol not in {row["instrument"] for row in held}:
            continue
        worth = {row["instrument"]: row["shares"] * view.price.get(row["instrument"], 0.0) for row in held}
        same = sum(value for code, value in worth.items() if sector and context.sectors.get(code) == sector)
        r["portfolio"].append(
            {
                "portfolio": portfolio["id"],
                "strategy": BY_NAME[portfolio["name"]].title,
                "weight": worth[symbol] / last["value"],
                "weight_limit": settings.risk.max_position,
                "sector_weight": same / last["value"],
                "sector_limit": settings.risk.max_sector,
            }
        )


def _news(db: Database, market: str, symbol: str, now: datetime, r: Dict[str, Any]) -> None:
    counts = {"OLUMLU": 0, "NOTR": 0, "OLUMSUZ": 0}
    rows = known_news(db, market, now, instrument=symbol, days=90, limit=200)
    for row in rows:
        counts[row["sentiment"]] += 1
    r["sentiment"] = counts
    r["news"] = [
        {
            name: row[name]
            for name in ("title", "source", "url", "published_at", "available_at", "event", "sentiment", "relevance")
        }
        | {"is_synthetic": bool(row["is_synthetic"])}
        for row in sorted(rows, key=lambda row: (-row["relevance"], -row["id"]))[:10]
    ]
    r["risks"] += [
        f"{row['published_at'][:10]} {EVENTS[row['event']]}: {row['title']} ({row['source']})"
        for row in rows
        if row["sentiment"] == "OLUMSUZ" and row["event"] in _CONCERNS
    ][:5]
    if not rows:
        r["missing"].append("Son 90 günde bu şirketle eşleşen haber veya bildirim yok")


def analyse_stock(
    db: Database,
    clock: MarketClock,
    context: Optional[MarketContext],
    symbol: str,
    now: datetime,
    *,
    settings: MarketSettings,
    folder: Path,
    registry: ModelRegistry,
) -> StockReport:
    """Collect everything known at ``now``. ``context`` is ``None`` if there are no permitted prices."""
    r: Dict[str, Any] = {name: [] for name in ("models", "news", "portfolio", "data_quality", "risks", "missing")}
    r.update(technical={}, fundamental={})
    _news(db, clock.market.code, symbol, now, r)
    for halt in db.rows("SELECT * FROM halts WHERE scope = ?", [ALL]):
        r["risks"].append(f"Acil durdurma etkin: {halt['reason']}")
    obstacle, session = None, None
    if context is None:
        obstacle = "DATA_UNAVAILABLE: bu pazar için izinli fiyat verisi yok"
        r["missing"] += ["Fiyatlar ve teknik göstergeler", "Bilanço verisi", "Model tahmini"]
    elif symbol not in context.shares:
        obstacle = "Hisse veri setinde yok"
        r["missing"] += ["Fiyatlar ve teknik göstergeler", "Model tahmini"]
    else:
        r["technical"] = _technical(context, symbol) if context.history.close[symbol].notna().any() else {}
        session = context.last_session
        r["data_quality"] += context.labels
        problems = [context.incomplete(clock.latest_ready(now))]
        known = context.history.close[symbol]
        if not np.isfinite(known.loc[session]):
            problems.append(f"{session} seansında bu hissenin fiyatı yok")
        problems.append(context.jump(symbol, session))
        if known.notna().sum() < _MIN_SESSIONS:
            problems.append(f"yalnızca {int(known.notna().sum())} seanslık fiyat var")
        r["data_quality"] += [text for text in problems if text]
        obstacle = next((text for text in problems if text), None)
        if context.facts is None:
            r["missing"].append("Bilanço verisi")
        else:
            # Without price ratios: they need the change in the number of shares since the balance sheet.
            metrics = compute_metrics(context.facts, symbol, now)
            r["fundamental"] = {n: metrics[n].value for n in _FIGURES if n in metrics and metrics[n].value is not None}
            if not r["fundamental"]:
                r["missing"].append("Bu şirketin o tarihte açıklanmış güncel bilançosu")
        _portfolio(db, context, symbol, settings, r)
        if obstacle is None:
            _models(db, context, symbol, now, folder, registry, r)
    classification, reason = _classify(obstacle, r["models"])
    if any(model["model_status"] != "VALIDATED" for model in r["models"]):
        r["risks"].append("Model doğrulanmamış (UNVALIDATED); sınıflandırma yalnızca araştırma içindir.")
    return StockReport(
        symbol, clock.market.code, stamp(now), str(session) if session else None, classification, reason, **r
    )


def _classify(obstacle: Optional[str], models: List[Dict[str, Any]]) -> tuple:
    if obstacle:
        return INSUFFICIENT_DATA, obstacle
    if not models:
        return NO_SIGNAL, "Bu hisse için çalışan bir model yok"
    troubled = [model for model in models if model["data_quality"] != "ok"]
    if troubled:
        return INSUFFICIENT_DATA, f"Model girdilerinde sorun var: {troubled[0]['data_quality']}"
    classes = {model["classification"] for model in models}
    if len(classes) > 1:
        return NO_SIGNAL, "Modeller farklı sonuç veriyor: " + ", ".join(
            f"{model['strategy']} {model['classification']}" for model in models
        )
    return classes.pop(), "Çalışan bütün modeller aynı sınıfı verdi; haber ve bilanço bu sonucu değiştirmez"


def to_text(report: StockReport) -> str:
    """Write the report in Turkish."""
    titles = {
        "distance_to_average_200": "200 günlük ortalamaya uzaklık",
        "distance_to_high_250": "250 günlük zirveye uzaklık",
        "yearly_volatility_20": "yıllık oynaklık (20 gün)",
        **{f"return_{days}": f"{days} seanslık getiri" for days in (1, 5, 20, 60, 250)},
        "revenue": "satış geliri",
        "revenue_growth": "satış büyümesi",
        "net_income": "net kâr",
        "earnings_growth": "kâr büyümesi",
        "net_margin": "net kâr marjı",
        "return_on_equity": "özkaynak kârlılığı",
        "debt_to_equity": "borç / özkaynak",
    }
    plain = {"revenue", "net_income", "debt_to_equity"}

    def figures(values: Dict[str, float]) -> List[str]:
        return [
            f"  {titles[name]}: {number(value) if name in plain else percent(value)}"
            for name, value in values.items()
            if name in titles
        ] or ["  veri yok"]

    lines = [
        f"{report.symbol} ({report.market}) · {local_time(report.created_at)} · son fiyat seansı: {report.price_session or 'yok'}",
        f"SONUÇ: {report.classification} – {report.reason}",
        "\nTeknik (temettü hariç)",
        *([f"  kapanış: {number(report.technical['close'])}"] if "close" in report.technical else []),
        *figures(report.technical),
        "\nTemel",
        *figures(report.fundamental),
        "\nModeller",
        *(
            f"  {m['strategy']}: {m['classification']}, sıra {m['rank']}/{m['universe_size']}, durum {m['model_status']}; "
            f"{m['evidence']}. En etkili girdiler: {m['explanation']}"
            for m in report.models
        ),
        *([] if report.models else ["  yok"]),
        f"\nHaberler (90 gün; olumlu {report.sentiment['OLUMLU']}, nötr {report.sentiment['NOTR']}, "
        f"olumsuz {report.sentiment['OLUMSUZ']}; kural tabanlı, yanılabilir)",
        *(
            f"  {local_time(n['published_at'])} [{EVENTS[n['event']]}, {SENTIMENTS[n['sentiment']]}] {n['title']} – {n['source']}"
            f"{' ' + n['url'] if n['url'] else ''}"
            for n in report.news
        ),
        *([] if report.news else ["  yok"]),
        "\nSanal portföyler",
        *(
            f"  {p['strategy']}: ağırlık {percent(p['weight'])} (sınır {percent(p['weight_limit'])}), "
            f"sektör {percent(p['sector_weight'])} (sınır {percent(p['sector_limit'])})"
            for p in report.portfolio
        ),
        *([] if report.portfolio else ["  bu hisse yok"]),
    ]
    for title, texts in (
        ("Veri kalitesi", report.data_quality),
        ("Riskler", report.risks),
        ("Eksikler", report.missing),
    ):
        lines += [f"\n{title}", *(f"  • {text}" for text in texts or ["bilinen bir kayıt yok"])]
    return "\n".join([*lines, f"\n{report.disclaimer}"])
