"""The prospective evaluation: when it may start, which sessions count and how reliable the record is.

The clock starts only when the user says so in writing and the data are real,
current and complete enough. Replays and invented prices never count. Nothing
here starts, sells or validates anything by itself.
"""

import json
from datetime import date, datetime
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from qlib_bist.backtesting import Assumptions, performance
from qlib_bist.backtesting.simulator import SimulationResult
from qlib_bist.models.governance import ModelRegistry

from .database import Database, stamp
from .engine import active_portfolios, market_clock, set_up
from .market import MarketContext
from .readiness import TRAINING, check_data
from .settings import MarketSettings
from .updates import source_of

MIN_SESSIONS = 20  # below it, yearly figures say nothing at all
MIN_SECTORS = 0.8  # share of the companies; an order for a share without a sector is refused
NOT_STARTED = "Sanal izleme başlatılmadı; portföy açılmaz. Başlatmak için: .\\bot.cmd izlemeyi-baslat {market}"


class NotSuitable(ValueError):
    """The data do not allow a prospective evaluation yet."""


def _name(market: str) -> str:
    return f"izleme:{market}"


def started(db: Database, market: str) -> Optional[Dict[str, Any]]:
    """Return when the user started the evaluation of a market, or ``None``."""
    text = db.control(_name(market))
    return json.loads(text) if text else None


def require_started(db: Database, market: str) -> None:
    if started(db, market) is None:
        raise NotSuitable(NOT_STARTED.format(market=market))


def obstacles(db: Database, context: MarketContext, now: datetime) -> List[str]:
    """Return why the evaluation cannot start with these data. Empty if it can."""
    clock, market = context.clock, context.code
    found = [] if source_of(db, market) else ["Kayıtlı bir veri kaynağı yok; günlük güncelleme yapılamaz."]
    session = clock.latest_ready(now)
    if context.last_session < session:
        found.append(f"Veri güncel değil: son seans {context.last_session}, beklenen {session}.")
    elif problem := context.incomplete(session):
        found.append(problem)
    found += check_data(context.data).missing(TRAINING)
    known = sum(code in context.sectors for code in context.shares)
    if known < MIN_SECTORS * len(context.shares):
        found.append(
            f"Sektörü bilinen hisse {known}/{len(context.shares)}. Eksiği sektorler-{market}.csv dosyasına yazın."
        )
    return found


def start(
    db: Database,
    settings: MarketSettings,
    context: MarketContext,
    now: datetime,
    *,
    models: Any,
    registry: ModelRegistry,
) -> List[str]:
    """Open the portfolios and start the clock. Only call this after the written approval of the user."""
    market = context.code
    if found := obstacles(db, context, now):
        raise NotSuitable(f"{market} izlemesi başlatılamaz. " + " ".join(found))
    messages = set_up(db, settings, context, now, models=models, registry=registry)
    with db.transaction():
        if started(db, market) is None:
            authorise(db, market, now, context.snapshot)
        # The cycle that was waiting for this moment may run at once.
        db.run(
            """UPDATE job_runs SET attempts = 0, finished_at = NULL WHERE market = ? AND job = 'dongu'
               AND status = 'BEKLIYOR'""",
            [market],
        )
    return messages


def authorise(db: Database, market: str, now: datetime, snapshot: str) -> None:
    """Record the approval of the user."""
    entry = {"at": stamp(now), "snapshot": snapshot}
    db.set_control(_name(market), json.dumps(entry))
    db.audit(now, "kullanıcı", "izleme başlatıldı", {"market": market, **entry})


def attendance(db: Database, row: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    """Compare the sessions since the start with the time at which each one was recorded.

    A session counts if the bot processed real prices before the next session opened. One that was
    caught up later was valued but not traded, so it is shown as missed. The first row of every
    portfolio is only its starting capital.
    """
    clock = market_clock(row["market"])
    recorded = {
        value["session"]: value["recorded_at"]
        for value in db.rows("SELECT session, recorded_at FROM valuations WHERE portfolio_id = ?", [row["id"]])
    }
    first = date.fromisoformat(row["first_session"])
    last = max(map(date.fromisoformat, recorded), default=first)
    if now is not None and not row["closed_at"]:
        last = max(last, clock.latest_ready(now))
    on_time, missed = [], []
    for session in clock.sessions:
        if not first < session.day <= last:
            continue
        deadline = stamp(clock.session(clock.after(session.day)).opens)
        if recorded.get(str(session.day), "9") < deadline:
            on_time.append(session.day)
        elif str(session.day) in recorded or (now is not None and stamp(now) >= deadline):
            missed.append(session.day)
    real = not row["is_synthetic"]
    return {
        "processed": max(0, len(recorded) - 1),
        "sessions": len(on_time) if real else 0,
        "missed_sessions": len(missed),
        "missed_days": [str(day) for day in missed[-10:]],
        "counts": real,
    }


def simulation(db: Database, row: Dict[str, Any], *, least: int = MIN_SESSIONS) -> Optional[SimulationResult]:
    """Return a paper portfolio in the form that ``performance`` measures, or ``None`` if it is too young."""
    values = db.rows(
        "SELECT session, value, settled_cash + unsettled_cash AS cash FROM valuations WHERE portfolio_id = ? ORDER BY session",
        [row["id"]],
    )
    if len(values) <= least:
        return None
    table = pd.DataFrame(values).set_index("session").astype("float64")
    table.index = pd.to_datetime(table.index)
    trades = db.rows(
        """SELECT e.session AS date, o.instrument, e.shares, e.price, e.commission, e.slippage
           FROM executions e JOIN orders o ON o.id = e.order_id WHERE o.portfolio_id = ? ORDER BY e.id""",
        [row["id"]],
    )
    income = db.one(
        "SELECT total(amount) AS t FROM transactions WHERE portfolio_id = ? AND kind = 'NAKIT_HAK'", [row["id"]]
    )
    config = row["config"] if isinstance(row["config"], dict) else json.loads(row["config"])
    return SimulationResult(
        Assumptions(**config["costs"]),
        table["value"],
        1 - table["cash"] / table["value"],
        pd.DataFrame(trades, columns=["date", "instrument", "shares", "price", "commission", "slippage"]),
        income["t"] if income else 0.0,
    )


def risk_adjusted(db: Database, row: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """Return yearly volatility, Sharpe and Sortino ratio after costs, or ``None`` for a young portfolio."""
    result = simulation(db, row)
    if result is None:
        return {"volatility": None, "sharpe": None, "sortino": None}
    figures = performance(result)
    volatility = float(result.account.pct_change().iloc[1:].std() * np.sqrt(252))
    values = {"volatility": volatility, "sharpe": figures["sharpe"], "sortino": figures["sortino"]}
    return {name: value if np.isfinite(value) else None for name, value in values.items()}


def reliability(db: Database, market: str, since: str) -> Dict[str, int]:
    """Count how the daily jobs ended since a session."""
    rows = db.rows("SELECT status, attempts FROM job_runs WHERE market = ? AND session >= ?", [market, since])
    done = [row for row in rows if row["status"] == "TAMAMLANDI"]
    return {
        "jobs": len(rows),
        "completed": len(done),
        "repeated": sum(row["attempts"] > 1 for row in done),
        "failed": sum(row["status"] == "HATA" for row in rows),
        "interrupted": sum(row["status"] == "YARIDA_KALDI" for row in rows),
        "waiting": sum(row["status"] == "BEKLIYOR" for row in rows),
    }


def running_since(db: Database, market: str) -> Optional[str]:
    """Return the first session of the oldest running portfolio."""
    return min((row["first_session"] for row in active_portfolios(db, market)), default=None)
