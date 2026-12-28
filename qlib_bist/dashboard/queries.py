"""Everything the pages show, as plain tables and dictionaries. Reads only.

Figures come from the modules that define them: ``build_report``, ``performance``,
``RiskEngine.assess`` and ``analyse_stock``. Nothing is calculated a second way here.
"""

import json
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from qlib_bist.backtesting import Assumptions, performance
from qlib_bist.backtesting.simulator import SimulationResult
from qlib_bist.config.paths import RuntimePaths
from qlib_bist.models.governance import ModelRegistry
from qlib_bist.models.portable import MAX_FILE_BYTES
from qlib_bist.paper_trading.database import Database
from qlib_bist.paper_trading.engine import ALL
from qlib_bist.paper_trading.market import MarketContext
from qlib_bist.paper_trading.strategies import BY_NAME, STRATEGIES
from qlib_bist.risk import PortfolioState, RiskEngine, RiskProfile

from .indicators import rsi

ORDER = {strategy.name: number for number, strategy in enumerate(STRATEGIES)}
REFERENCE = "al_ve_tut"  # compared with, if the data contain no index
MIN_SESSIONS = 20  # below it, yearly figures say nothing at all


def portfolios(db: Database, market: str, *, closed: bool = False) -> List[Dict[str, Any]]:
    """Return the portfolios with their frozen version, in the fixed order of the strategies."""
    rows = db.rows(
        f"""SELECT p.*, v.name, v.version, v.config, v.config_sha256, v.model_version, v.model_sha256, v.model_status,
                   v.evaluation_start, v.created_at AS frozen_at
            FROM portfolios p JOIN strategy_versions v ON v.id = p.strategy_version_id
            WHERE p.market = ? {'' if closed else 'AND p.closed_at IS NULL'}""",
        [market],
    )
    for row in rows:
        row["title"], row["config"] = BY_NAME[row["name"]].title, json.loads(row["config"])
    return sorted(rows, key=lambda row: (row["closed_at"] is not None, ORDER[row["name"]], -row["version"]))


def equity(db: Database, portfolio: int) -> pd.DataFrame:
    """Return the value at every close; the first row is the starting capital."""
    rows = db.rows(
        """SELECT session, value, settled_cash, unsettled_cash, drawdown, benchmark FROM valuations
           WHERE portfolio_id = ? ORDER BY session""",
        [portfolio],
    )
    names = ["session", "value", "settled_cash", "unsettled_cash", "drawdown", "benchmark"]
    table = pd.DataFrame(rows, columns=names).set_index("session")
    table.index = pd.to_datetime(table.index)
    return table.astype("float64")


def daily_change(curve: pd.DataFrame) -> Tuple[Optional[float], Optional[float]]:
    """Return the change since the previous close, as an amount and as a fraction."""
    if len(curve) < 2:
        return None, None
    last, before = curve["value"].iloc[-1], curve["value"].iloc[-2]
    return float(last - before), float(last / before - 1)


def orders(db: Database, portfolio: int, *, limit: int = 500) -> pd.DataFrame:
    return pd.DataFrame(
        db.rows(
            """SELECT decision_session, target_session, instrument, requested, approved, reference_price, outcome, status,
                      reasons, explanation, result FROM orders WHERE portfolio_id = ? ORDER BY id DESC LIMIT ?""",
            [portfolio, limit],
        )
    )


def transactions(db: Database, portfolio: int, *, limit: int = 1000) -> pd.DataFrame:
    return pd.DataFrame(
        db.rows(
            """SELECT t.session, t.kind, t.instrument, t.shares, t.price, t.amount, e.commission, e.slippage, t.note
               FROM transactions t LEFT JOIN orders o ON o.portfolio_id = t.portfolio_id AND o.instrument = t.instrument
                    AND o.target_session = t.session AND t.kind IN ('ALIM', 'SATIM') AND o.status IN ('GERCEKLESTI', 'KISMEN')
               LEFT JOIN executions e ON e.order_id = o.id
               WHERE t.portfolio_id = ? ORDER BY t.id DESC LIMIT ?""",
            [portfolio, limit],
        )
    )


def pending_cash(db: Database, portfolio: int) -> pd.DataFrame:
    return pd.DataFrame(
        db.rows(
            """SELECT due_session, total(amount) AS amount FROM pending_cash
               WHERE portfolio_id = ? AND settled_session IS NULL GROUP BY due_session ORDER BY due_session""",
            [portfolio],
        )
    )


def risk_events(db: Database, market: str, *, portfolio: Optional[int] = None, limit: int = 200) -> pd.DataFrame:
    """Return the newest events of a market, or of one of its portfolios, with those that concern everything."""
    condition, values = ("p.market = ?", [market]) if portfolio is None else ("p.id = ?", [portfolio])
    rows = db.rows(
        f"""SELECT e.session, e.recorded_at, e.code, e.message, v.name FROM risk_events e
            LEFT JOIN portfolios p ON p.id = e.portfolio_id LEFT JOIN strategy_versions v ON v.id = p.strategy_version_id
            WHERE {condition} OR e.portfolio_id IS NULL ORDER BY e.id DESC LIMIT ?""",
        [*values, limit],
    )
    for row in rows:
        row["portfolio"] = BY_NAME[row.pop("name")].title if row["name"] else "Tüm portföyler"
        row["session"] = row["session"] or row["recorded_at"][:10]
    return pd.DataFrame(rows)


def halts(db: Database, market: str) -> List[Dict[str, Any]]:
    """Return the active halts that concern a market, the general one first."""
    names = {str(row["id"]): row["title"] for row in portfolios(db, market)}
    rows = [row for row in db.rows("SELECT * FROM halts ORDER BY since") if row["scope"] in (ALL, *names)]
    for row in rows:
        row["title"] = names.get(row["scope"], "Tüm portföyler")
    return sorted(rows, key=lambda row: row["scope"] != ALL)


def simulation(db: Database, row: Dict[str, Any]) -> Optional[SimulationResult]:
    """Return a paper portfolio in the form that ``performance`` measures, or ``None`` if it is too young."""
    curve = equity(db, row["id"])
    if len(curve) <= MIN_SESSIONS:
        return None
    trades = db.rows(
        """SELECT e.session AS date, o.instrument, e.shares, e.price, e.commission, e.slippage
           FROM executions e JOIN orders o ON o.id = e.order_id WHERE o.portfolio_id = ? ORDER BY e.id""",
        [row["id"]],
    )
    income = db.one(
        "SELECT total(amount) AS t FROM transactions WHERE portfolio_id = ? AND kind = 'NAKIT_HAK'", [row["id"]]
    )
    names = ["date", "instrument", "shares", "price", "commission", "slippage"]
    cash = curve["settled_cash"] + curve["unsettled_cash"]
    return SimulationResult(
        Assumptions(**row["config"]["costs"]),
        curve["value"],
        1 - cash / curve["value"],
        pd.DataFrame(trades, columns=names),
        income["t"] if income else 0.0,
    )


def comparison(db: Database, market: str) -> Tuple[pd.DataFrame, Optional[str]]:
    """Return net figures of the running portfolios and the name of what they are compared with."""
    rows = portfolios(db, market)
    curves = {row["name"]: equity(db, row["id"]) for row in rows}
    marks = next(
        (curve["benchmark"] for curve in curves.values() if len(curve) and curve["benchmark"].notna().all()), None
    )
    title = "Endeks" if marks is not None else None
    if marks is None and REFERENCE in curves:
        marks, title = curves[REFERENCE]["value"], BY_NAME[REFERENCE].title
    found = []
    for row in rows:
        entry = {"name": row["name"], "title": row["title"], "sessions": max(0, len(curves[row["name"]]) - 1)}
        result = simulation(db, row)
        if result is not None:
            same = marks is not None and result.account.index.isin(marks.index).all()
            other = marks.reindex(result.account.index) if marks is not None and same else None
            if row["name"] == REFERENCE and title != "Endeks":
                other = None
            entry.update(performance(result, other))
        found.append(entry)
    return pd.DataFrame(found), title


def scanner(db: Database, context: MarketContext) -> pd.DataFrame:
    """Return one row for every share of the data set, with what is known after the last session."""
    history, session = context.history, context.last_session
    codes = sorted(context.shares)
    close = history.close[codes]
    adjusted = close * history.share_ratio[codes].cumprod()
    position = close.index.get_loc(session)
    known = adjusted.iloc[: position + 1]
    names = (
        context.data.instruments.to_pandas().drop_duplicates("instrument_id", keep="last").set_index("instrument_id")
    )
    filled = known.ffill()
    table = pd.DataFrame(index=pd.Index(codes, name="instrument"))
    table["name"] = names["name"].reindex(codes)
    table["sector"] = [context.sectors.get(code) for code in codes]
    table["close"] = close.iloc[position]
    table["change"] = known.iloc[-1] / filled.shift(1).iloc[-1] - 1
    table["volume"] = history.volume[codes].iloc[position]
    for days in (20, 60):
        table[f"return_{days}"] = known.iloc[-1] / known.shift(days).iloc[-1] - 1
    table["rsi"] = rsi(filled).iloc[-1].where(known.iloc[-1].notna())
    table["trend"] = known.iloc[-1] / known.iloc[-200:].mean().where(known.iloc[-200:].count() >= 200) - 1
    first = history.close.index[max(0, position - 19)]
    jumps = context.jumps_since(first, session)
    counts = close.iloc[: position + 1].notna().sum()

    def quality(code: str) -> str:
        if not np.isfinite(table.at[code, "close"]):
            return "Fiyat yok"
        if code in jumps:
            return "Sıçrama, incelenmeli"
        return "Kısa geçmiş" if counts[code] < 60 else "Tamam"

    table["quality"] = [quality(code) for code in codes]
    for row in portfolios(db, context.code):
        if row["model_version"]:
            signals = last_signals(db, row["id"])
            chosen = signals.set_index("instrument") if len(signals) else pd.DataFrame(columns=["rank", "weight"])
            table[f"rank_{row['name']}"] = chosen["rank"].reindex(codes).astype("float64")
            table[f"chosen_{row['name']}"] = (chosen["weight"].reindex(codes).astype("float64") > 0).to_numpy()
    return table.replace([np.inf, -np.inf], np.nan)


def last_signals(db: Database, portfolio: int) -> pd.DataFrame:
    """Return the ranking of the newest decision of a portfolio."""
    return pd.DataFrame(
        db.rows(
            """SELECT session, instrument, rank, score, weight, note FROM signals WHERE portfolio_id = ? AND session =
               (SELECT max(session) FROM signals WHERE portfolio_id = ?) ORDER BY rank""",
            [portfolio, portfolio],
        )
    )


def exposure(db: Database, row: Dict[str, Any], context: Optional[MarketContext]) -> Optional[Dict[str, Any]]:
    """Measure the risk of a portfolio after its last valued session, against its frozen limits.

    The engine gets no halt switch, so that looking at the page cannot stop anything.
    """
    curve = equity(db, row["id"])
    if context is None or not len(curve) or curve.index[-1].date() not in context.history.close.index:
        return None
    session = curve.index[-1].date()
    held = {
        r["instrument"]: r["shares"]
        for r in db.rows("SELECT instrument, shares FROM positions WHERE portfolio_id = ?", [row["id"]])
    }
    account = pd.Series([float(row["capital"]), *curve["value"].iloc[:-1]], dtype=float)
    state = PortfolioState(curve["settled_cash"].iloc[-1], curve["unsettled_cash"].iloc[-1], held, account)
    profile = RiskProfile(**row["config"]["risk"])
    report = RiskEngine(Assumptions(**row["config"]["costs"]), profile, None).assess(state, context.view(session))
    return {"session": session, "profile": profile, **asdict(report)}


def model_file(path: Path) -> Dict[str, Any]:
    """Return what a model file of this computer says about itself, without its numbers."""
    if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
        return {}
    content = json.loads(path.read_text(encoding="utf-8"))
    about = content.get("description", {})
    return {
        "family": content["spec"]["family"],
        "settings": content["spec"]["settings"],
        "inputs": len(content["inputs"]),
        "trained_until": content["trained_until"],
        **{name: about.get(name) for name in ("market", "horizon", "is_synthetic", "data")},
    }


def imported_models(paths: RuntimePaths) -> List[Dict[str, Any]]:
    """Return the models that came from Google Colab."""
    registry = ModelRegistry(paths.models / "registry.jsonl")
    return [
        {"model_version": path.stem, "status": registry.status(path.stem).value, **model_file(path)}
        for path in sorted(paths.models.glob("*.json"))
    ]


def evaluations(paths: RuntimePaths, currency: str) -> List[Dict[str, Any]]:
    """Return the stored tests of models on past data, of the markets with this currency."""
    found = []
    for path in sorted(paths.research.glob("*/evaluation.json")):
        content = json.loads(path.read_text(encoding="utf-8"))
        if content["assumptions"]["currency"] == currency:
            found.append({"data": path.parent.name, **content})
    return found


def provenance(context: MarketContext, symbol: str) -> pd.DataFrame:
    """Return where the prices of a share come from."""
    prices = context.data.daily_prices.to_pandas(date_as_object=True)
    own = prices[prices["instrument_id"] == symbol].groupby("provenance_id")["date"].agg(["min", "max", "size"])
    sources = context.data.provenance.to_pandas().set_index("provenance_id")
    return own.join(sources[["provider", "source", "retrieved_at"]]).reset_index(drop=True)


def freshness(db: Database, market: str) -> Optional[Dict[str, Any]]:
    return db.one("SELECT * FROM snapshots WHERE market = ? ORDER BY id DESC LIMIT 1", [market])


def jobs(db: Database, market: str, *, limit: int = 12) -> pd.DataFrame:
    return pd.DataFrame(
        db.rows(
            """SELECT session, job, status, attempts, finished_at, detail FROM job_runs WHERE market = ?
               ORDER BY started_at DESC LIMIT ?""",
            [market, limit],
        )
    )


def audit(db: Database, *, actions: Tuple[str, ...] = (), limit: int = 50) -> pd.DataFrame:
    where = f"WHERE action IN ({', '.join('?' * len(actions))})" if actions else ""
    return pd.DataFrame(
        db.rows(f"SELECT at, actor, action, detail FROM audit {where} ORDER BY id DESC LIMIT ?", [*actions, limit])
    )


def day(moment: Any) -> str:
    """Write a date the Turkish way."""
    if moment is None or moment != moment:
        return "yok"
    value = date.fromisoformat(moment[:10]) if isinstance(moment, str) else moment
    return f"{value:%d.%m.%Y}" if isinstance(value, (date, datetime)) else str(value)
