"""The daily cycle of the paper portfolios.

For every finished session, in this order: settled cash arrives, corporate actions
take effect, orders approved earlier are filled at the open, the portfolio is valued
at the close and its risk is measured. Only for the newest session, and only while
the next one has not opened, are new orders proposed and reviewed. A session that was
missed is therefore accounted for later, but never traded with hindsight.

All of this is one database transaction per portfolio and session, so an interrupted
run changes nothing and a repeated run finds nothing left to do.
"""

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

from qlib_bist.backtesting import Assumptions
from qlib_bist.markets import get_market
from qlib_bist.models.governance import ModelRegistry, Status
from qlib_bist.models.regressors import FittedModel
from qlib_bist.risk import Decision, Order, PortfolioState, RiskEngine, RiskProfile

from .clock import MarketClock
from .database import Database, stamp
from .execution import fill_order
from .market import MarketContext
from .settings import MarketSettings
from .strategies import (
    BY_NAME,
    RULES_VERSION,
    STRATEGIES,
    IntegrityError,
    NotEnoughData,
    Strategy,
    digest,
    freeze,
    load_model,
    propose,
    train_model,
)

ALL = "HEPSI"  # scope of a halt that covers every portfolio
TARGET_SESSIONS = 5  # sessions in which the rest of a decision may still be ordered


class DatabaseHalt:
    """Emergency halt of one portfolio, or of all, stored in the database. Used by ``RiskEngine``."""

    def __init__(self, db: Database, scope: str, now: datetime) -> None:
        self._db, self.scope, self._now = db, scope, now

    def _active(self) -> Optional[Dict[str, Any]]:
        return self._db.one("SELECT * FROM halts WHERE scope IN (?, ?) ORDER BY since", [ALL, self.scope])

    @property
    def reason(self) -> Optional[str]:
        active = self._active()
        return active["reason"] if active else None

    @property
    def since(self) -> Optional[str]:
        active = self._active()
        return active["since"] if active else None

    def trip(self, reason: str) -> None:
        """Stop the portfolio. An active halt keeps its first reason."""
        if self._db.one("SELECT 1 FROM halts WHERE scope = ?", [self.scope]):
            return
        self._db.add("halts", scope=self.scope, reason=reason, since=stamp(self._now))
        portfolio = None if self.scope == ALL else int(self.scope)
        self._db.add("risk_events", portfolio_id=portfolio, code="halted", message=reason, recorded_at=stamp(self._now))


def halt_all(db: Database, reason: str, now: datetime) -> int:
    """Stop every portfolio and cancel orders whose session has not opened. Return how many were cancelled."""
    if not reason.strip():
        raise ValueError("Bir neden yazılmalı")
    with db.transaction():
        DatabaseHalt(db, ALL, now).trip(reason)
        db.audit(now, "kullanıcı", "acil durdurma", reason)
        cancelled = 0
        for order in db.rows(
            """SELECT o.id, o.target_session, p.market FROM orders o JOIN portfolios p ON p.id = o.portfolio_id
               WHERE o.status = 'BEKLIYOR'"""
        ):
            if now < market_clock(order["market"]).session(date.fromisoformat(order["target_session"])).opens:
                cancelled += db.run(
                    "UPDATE orders SET status = 'IPTAL', result = 'Acil durdurma' WHERE id = ?", [order["id"]]
                )
        db.run("DELETE FROM targets")
    return cancelled


def release_halt(db: Database, scope: str, reason: str, now: datetime) -> bool:
    """End a halt. Only call this on the explicit instruction of the user."""
    if not reason.strip():
        raise ValueError("Bir neden yazılmalı")
    with db.transaction():
        if not db.run("DELETE FROM halts WHERE scope = ?", [scope]):
            return False
        portfolio = None if scope == ALL else int(scope)
        db.add("risk_events", portfolio_id=portfolio, code="released", message=reason, recorded_at=stamp(now))
        db.audit(now, "kullanıcı", "durdurma kaldırıldı", {"scope": scope, "reason": reason})
    return True


_CLOCKS: Dict[str, MarketClock] = {}


def market_clock(code: str) -> MarketClock:
    """Return the clock of a market. Building it takes a moment, so it is kept."""
    if code not in _CLOCKS:
        _CLOCKS[code] = MarketClock(get_market(code))
    return _CLOCKS[code]


@dataclass
class CycleResult:
    """What one run did in one market."""

    market: str
    session: Optional[date] = None  # newest session that every portfolio has reached
    processed: int = 0  # portfolio sessions
    orders: int = 0
    waiting: List[str] = field(default_factory=list)  # reasons why a portfolio could not go on

    @property
    def complete(self) -> bool:
        return not self.waiting


def active_portfolios(db: Database, market: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return running portfolios with their frozen strategy version."""
    where = "" if market is None else "AND p.market = ?"
    return db.rows(
        f"""SELECT p.*, v.name, v.version, v.config, v.config_sha256, v.model_version, v.model_sha256,
                   v.model_status, v.evaluation_start
            FROM portfolios p JOIN strategy_versions v ON v.id = p.strategy_version_id
            WHERE p.closed_at IS NULL {where} ORDER BY p.id""",
        [] if market is None else [market],
    )


def create_portfolio(
    db: Database,
    strategy: Strategy,
    settings: MarketSettings,
    context: MarketContext,
    now: datetime,
    *,
    models: Path,
    registry: ModelRegistry,
    purpose: str = "RESEARCH",
    review: str = "",
) -> int:
    """Freeze a strategy and give it an own portfolio. An older version of the strategy is closed.

    The purpose ``VALIDATED`` needs a validated model and a written ``review`` by a person. Nothing in the
    program ever asks for it, however long a portfolio has been running.
    """
    version, sha256, status = None, None, None
    if strategy.model is not None:
        version, sha256 = train_model(strategy, context, models, registry)
        status = registry.status(version)
    if purpose == "VALIDATED" and status is not Status.VALIDATED:
        raise PermissionError("Doğrulanmamış bir strateji doğrulanmış portföyü yönetemez")
    if purpose == "VALIDATED" and not review.strip():
        raise PermissionError("Doğrulanmış portföy için bir kişinin yazılı incelemesi gerekir")
    config = freeze(strategy, settings, version, sha256)
    first = context.clock.latest_ready(now)  # never in the past: results before today do not exist
    with db.transaction():
        previous = db.one(
            "SELECT max(version) AS v FROM strategy_versions WHERE market = ? AND name = ?",
            [settings.market, strategy.name],
        )
        number = (previous["v"] or 0) + 1 if previous else 1
        for old in active_portfolios(db, settings.market):
            if old["name"] == strategy.name:
                db.run("UPDATE portfolios SET closed_at = ? WHERE id = ?", [stamp(now), old["id"]])
                db.run(
                    "UPDATE strategy_versions SET retired_at = ? WHERE id = ?", [stamp(now), old["strategy_version_id"]]
                )
                db.run(
                    """UPDATE orders SET status = 'IPTAL', result = 'Yeni sürüm başladı'
                       WHERE portfolio_id = ? AND status = 'BEKLIYOR'""",
                    [old["id"]],
                )
                db.run("DELETE FROM targets WHERE portfolio_id = ?", [old["id"]])
        frozen = db.add(
            "strategy_versions",
            market=settings.market,
            name=strategy.name,
            version=number,
            config=json.dumps(config, sort_keys=True, ensure_ascii=False),
            config_sha256=digest(config),
            model_version=version,
            model_sha256=sha256,
            model_status=status.value if status else None,
            created_at=stamp(now),
            evaluation_start=str(context.clock.after(first)),
        )
        portfolio = db.add(
            "portfolios",
            strategy_version_id=frozen,
            market=settings.market,
            currency=settings.costs.currency,
            purpose=purpose,
            is_synthetic=int(context.data.is_synthetic),
            capital=settings.costs.capital,
            settled_cash=settings.costs.capital,
            first_session=str(first),
            created_at=stamp(now),
        )
        detail = {"market": settings.market, "strategy": strategy.name, "version": number, "config": digest(config)}
        if review.strip():
            detail["review"] = review.strip()
        db.audit(now, "kullanıcı", "yeni strateji sürümü", detail)
    return portfolio


def set_up(
    db: Database,
    settings: MarketSettings,
    context: MarketContext,
    now: datetime,
    *,
    models: Path,
    registry: ModelRegistry,
) -> List[str]:
    """Create the portfolios that do not exist yet. Return messages in Turkish."""
    existing = {portfolio["name"] for portfolio in active_portfolios(db, settings.market)}
    messages = []
    for strategy in STRATEGIES:
        if strategy.name in existing:
            continue
        try:
            create_portfolio(db, strategy, settings, context, now, models=models, registry=registry)
            messages.append(f"{settings.market} / {strategy.title}: portföy açıldı.")
        except NotEnoughData as problem:
            messages.append(f"{settings.market} / {strategy.title}: açılmadı. {problem}")
    return messages


def _settings(config: Mapping[str, Any]) -> MarketSettings:
    return MarketSettings(
        config["market"], Assumptions(**config["costs"]), RiskProfile(**config["risk"]), config["fundamental_filter"]
    )


class _Portfolio:
    """Processing of one portfolio. Every method runs inside the transaction of its session."""

    def __init__(
        self,
        db: Database,
        row: Mapping[str, Any],
        context: MarketContext,
        now: datetime,
        models: Path,
        registry: ModelRegistry,
    ) -> None:
        self.db, self.row, self.context, self.now = db, row, context, now
        self.id, self.clock, self.code = row["id"], context.clock, context.code
        config = json.loads(row["config"])
        if digest(config) != row["config_sha256"]:
            raise IntegrityError(f"{row['name']}: dondurulmuş strateji ayarları değişmiş")
        if config["rules"] != RULES_VERSION:
            raise IntegrityError(f"{row['name']}: program kuralları değişti; yeni bir sürüm başlatın")
        if bool(row["is_synthetic"]) != context.data.is_synthetic:
            raise IntegrityError("Sentetik ve gerçek veri aynı portföyde kullanılamaz")
        self.strategy, self.settings = BY_NAME[row["name"]], _settings(config)
        self.costs = config["costs"]
        self.models, self.registry = models, registry
        self.halt = DatabaseHalt(db, str(self.id), now)
        self.risk = RiskEngine(self.settings.costs, self.settings.risk, self.halt)  # type: ignore[arg-type]
        self._model: Optional[FittedModel] = None

    # Reading the state

    def last_valued(self) -> Optional[date]:
        found = self.db.one("SELECT max(session) AS s FROM valuations WHERE portfolio_id = ?", [self.id])
        return date.fromisoformat(found["s"]) if found and found["s"] else None

    def next_session(self) -> date:
        last = self.last_valued()
        return self.clock.after(last) if last else date.fromisoformat(self.row["first_session"])

    def holdings(self) -> Dict[str, float]:
        rows = self.db.rows("SELECT instrument, shares FROM positions WHERE portfolio_id = ?", [self.id])
        return {row["instrument"]: row["shares"] for row in rows}

    def cash(self) -> Tuple[float, float]:
        row = self.db.one(
            """SELECT settled_cash, (SELECT total(amount) FROM pending_cash
                                     WHERE portfolio_id = p.id AND settled_session IS NULL) AS due
               FROM portfolios p WHERE id = ?""",
            [self.id],
        )
        assert row is not None
        return row["settled_cash"], row["due"]

    def state(self, session: date) -> PortfolioState:
        """Return the account after ``session``. Losses count from the starting capital, also on the first day."""
        earlier = self.db.rows(
            "SELECT value FROM valuations WHERE portfolio_id = ? AND session < ? ORDER BY session",
            [self.id, str(session)],
        )
        account = pd.Series([float(self.row["capital"]), *(row["value"] for row in earlier)], dtype=float)
        settled, due = self.cash()
        return PortfolioState(settled, due, self.holdings(), account)

    # Bookkeeping

    def _book(self, session: date, kind: str, amount: float, *, later: bool, **values: Any) -> None:
        """Record a movement of cash. Income arrives after the settlement period of the market."""
        self.db.add("transactions", portfolio_id=self.id, session=str(session), kind=kind, amount=amount, **values)
        if later:
            due = str(self.clock.after(session, self.clock.market.settlement_on(session)))
            self.db.add("pending_cash", portfolio_id=self.id, amount=amount, due_session=due)
        else:
            self.db.run("UPDATE portfolios SET settled_cash = settled_cash + ? WHERE id = ?", [amount, self.id])

    def _set_position(self, instrument: str, shares: float, average_cost: float) -> None:
        self.db.run("DELETE FROM positions WHERE portfolio_id = ? AND instrument = ?", [self.id, instrument])
        if shares > 0:
            values = dict(instrument=instrument, shares=shares, average_cost=average_cost)
            self.db.add("positions", portfolio_id=self.id, **values)

    def settle(self, session: date) -> None:
        for row in self.db.rows(
            "SELECT * FROM pending_cash WHERE portfolio_id = ? AND settled_session IS NULL AND due_session <= ?",
            [self.id, str(session)],
        ):
            self.db.run("UPDATE pending_cash SET settled_session = ? WHERE id = ?", [str(session), row["id"]])
            self.db.run("UPDATE portfolios SET settled_cash = settled_cash + ? WHERE id = ?", [row["amount"], self.id])

    def corporate_actions(self, session: date) -> None:
        history = self.context.history
        for position in self.db.rows("SELECT * FROM positions WHERE portfolio_id = ?", [self.id]):
            code, shares = position["instrument"], position["shares"]
            if code not in history.close.columns:
                continue
            dividend = float(history.cash.at[session, code])
            ratio = float(history.share_ratio.at[session, code])
            if dividend:
                note = f"Hisse başına {dividend:g}; vergi kesintisi hesaba katılmadı."
                self._book(session, "NAKIT_HAK", shares * dividend, later=True, instrument=code, note=note)
            if ratio != 1:
                exact, lot = shares * ratio, self.clock.market.lot_size
                whole = float(np.floor(exact / lot + 1e-6) * lot)
                previous = self.context.view(self._before(session)).price[code]
                worth = max(0.0, (exact - whole) * (previous - dividend) / ratio)
                values = dict(instrument=code, shares=whole - shares, note=f"Oran {ratio:g}")
                self._book(session, "BOLUNME", worth, later=True, **values)
                self._set_position(code, whole, position["average_cost"] / ratio)
        for row in self.db.rows("SELECT * FROM targets WHERE portfolio_id = ?", [self.id]):
            ratio = self._ratio(session, row["instrument"])
            if ratio != 1:
                self.db.run(
                    "UPDATE targets SET shares = ? WHERE portfolio_id = ? AND instrument = ?",
                    [float(np.floor(row["shares"] * ratio + 1e-6)), self.id, row["instrument"]],
                )

    def _ratio(self, session: date, instrument: str) -> float:
        table = self.context.history.share_ratio
        return float(table.at[session, instrument]) if instrument in table.columns else 1.0

    def _before(self, session: date) -> date:
        index = self.context.history.close.index
        return index[index.get_loc(session) - 1]

    def fill(self, session: date) -> None:
        """Fill the approved orders of this session, sales first."""
        orders = self.db.rows(
            """SELECT * FROM orders WHERE portfolio_id = ? AND status = 'BEKLIYOR' AND target_session <= ?
               ORDER BY approved > 0, id""",
            [self.id, str(session)],
        )
        opens = stamp(self.clock.session(session).opens)
        since = self.halt.since
        for order in orders:
            if order["target_session"] != str(session) or order["recorded_at"] >= opens:
                self._finish(order, "IPTAL", "Emrin seansı geçti.")
                continue
            if since is not None and since < opens:
                self._finish(order, "IPTAL", "Acil durdurma")
                continue
            code = order["instrument"]
            held = self.holdings().get(code, 0.0)
            settled, _ = self.cash()
            wanted = float(np.trunc(order["approved"] * self._ratio(session, code)))
            fill = fill_order(
                self.context.history, session, code, wanted, held=held, settled_cash=settled, costs=self.costs
            )
            if not fill.shares:
                self._finish(order, "GERCEKLESMEDI", fill.note)
                continue
            self.db.add(
                "executions",
                order_id=order["id"],
                session=str(session),
                shares=fill.shares,
                price=fill.price,
                commission=fill.commission,
                slippage=fill.slippage,
                recorded_at=stamp(self.now),
            )
            kind = "ALIM" if fill.shares > 0 else "SATIM"
            values = dict(instrument=code, shares=fill.shares, price=fill.price)
            self._book(session, kind, fill.cash, later=fill.shares < 0, **values)
            old = self.db.one(
                "SELECT average_cost FROM positions WHERE portfolio_id = ? AND instrument = ?", [self.id, code]
            )
            average = old["average_cost"] if old else 0.0
            if fill.shares > 0:
                average = (held * average - fill.cash) / (held + fill.shares)
            self._set_position(code, held + fill.shares, average)
            self._finish(order, "GERCEKLESTI" if fill.shares == wanted else "KISMEN", fill.note)

    def _finish(self, order: Mapping[str, Any], status: str, result: str) -> None:
        self.db.run("UPDATE orders SET status = ?, result = ? WHERE id = ?", [status, result, order["id"]])

    def value(self, session: date) -> None:
        """Value the account at the close and measure its risk, which can trigger the halt."""
        view, held = self.context.view(session), self.holdings()
        missing = sorted(code for code in held if code not in view.price)
        if missing:
            raise ValueError(f"{', '.join(missing)} için hiç fiyat yok; portföy değerlenemiyor")
        stale = [code for code in held if view.price_age[code] > 0]
        state = self.state(session)
        value = state.settled_cash + state.unsettled_cash + sum(n * view.price[code] for code, n in held.items())
        peak = max(value, float(state.account.max()))
        self.db.add(
            "valuations",
            portfolio_id=self.id,
            session=str(session),
            value=value,
            settled_cash=state.settled_cash,
            unsettled_cash=state.unsettled_cash,
            drawdown=value / peak - 1,
            benchmark=self.context.benchmark(session),
            stale_positions=len(stale),
            snapshot=self.context.snapshot,
            recorded_at=stamp(self.now),
        )
        for reason in self.risk.assess(state, view).warnings:
            self._risk_event(session, reason.code, reason.message)

    def _risk_event(self, session: date, code: str, message: str) -> None:
        values = dict(portfolio_id=self.id, session=str(session), code=code, message=message)
        self.db.add("risk_events", **values, recorded_at=stamp(self.now))

    # Decisions

    def _decision_due(self, session: date) -> bool:
        last = self.db.one("SELECT max(session) AS s FROM decisions WHERE portfolio_id = ?", [self.id])
        if last is None or last["s"] is None:
            return True
        return (
            bool(self.strategy.every)
            and self.clock.between(date.fromisoformat(last["s"]), session) >= self.strategy.every
        )

    def _model_or_none(self) -> Optional[FittedModel]:
        if self.strategy.model is None:
            return None
        if self._model is None:
            self._model = load_model(self.models, self.row["model_version"], self.row["model_sha256"], self.context)
        return self._model

    def decide(self, session: date, blocked: Mapping[str, str]) -> int:
        """Propose orders for the next session and let the risk engine review them. Return their number."""
        view, state = self.context.view(session), self.state(session)
        target_session = self.clock.after(session)
        remaining = self.db.rows("SELECT * FROM targets WHERE portfolio_id = ? ORDER BY priority", [self.id])
        # Targets were calculated at the close of an earlier session. After a missed session they are too old.
        previous = self._before(session)
        missed = bool(remaining) and not self.db.one(
            "SELECT 1 FROM control WHERE name = ? AND value = ?", [f"zamaninda:{self.id}", str(previous)]
        )
        self.db.set_control(f"zamaninda:{self.id}", str(session))
        if missed:
            self.db.run("DELETE FROM targets WHERE portfolio_id = ?", [self.id])
            self.db.audit(self.now, "bot", "eski hedefler silindi", {"portfolio": self.id, "session": str(session)})
        proposed: List[Order] = []
        if self.halt.reason is not None:
            self.db.run("DELETE FROM targets WHERE portfolio_id = ?", [self.id])
            return 0
        if self._decision_due(session) or missed:
            if self.strategy.model is not None:
                status = self.registry.status(self.row["model_version"])
                if status in (Status.SUSPENDED, Status.RETIRED):
                    self._risk_event(session, "model_stopped", f"Model durumu {status.value}; yeni karar verilmedi.")
                    return 0
            if self.risk.assess(state, view).value is None:
                return 0  # the event was recorded with the valuation; the decision follows when prices are back
            proposal = propose(
                self.strategy, self.settings, self.context, session, self.now, blocked, self._model_or_none()
            )
            for text in proposal.excluded:
                self.db.data_event(self.now, self.code, session, "DISARIDA", text, f"{self.id}:{text[:40]}")
            if not proposal.scores:
                self._risk_event(session, "no_signal", "Karar için yeterli bilgi yok; işlem önerilmedi.")
                return 0
            self.db.add(
                "decisions", ignore=True, portfolio_id=self.id, session=str(session), recorded_at=stamp(self.now)
            )
            for rank, (code, score) in enumerate(proposal.scores.items(), start=1):
                self.db.add(
                    "signals",
                    portfolio_id=self.id,
                    session=str(session),
                    instrument=code,
                    score=score,
                    rank=rank,
                    weight=proposal.weights.get(code, 0.0),
                    model_version=self.row["model_version"],
                    note=proposal.notes.get(code, ""),
                    recorded_at=stamp(self.now),
                )
            order_of = {code: number for number, code in enumerate(proposal.scores)}
            proposed = self.risk.orders_for(proposal.weights, state, view)
            proposed.sort(key=lambda order: order_of.get(order.instrument, len(order_of)))
            self.db.run("DELETE FROM targets WHERE portfolio_id = ?", [self.id])
            last = str(self.clock.after(session, TARGET_SESSIONS - 1))
            for number, order in enumerate(proposed):
                self.db.add(
                    "targets",
                    portfolio_id=self.id,
                    instrument=order.instrument,
                    shares=max(0.0, state.shares.get(order.instrument, 0.0) + order.shares),
                    priority=number,
                    last_session=last,
                )
        else:
            self.db.run("DELETE FROM targets WHERE portfolio_id = ? AND last_session < ?", [self.id, str(session)])
            for row in remaining:
                difference = row["shares"] - state.shares.get(row["instrument"], 0.0)
                if row["last_session"] >= str(session) and difference and row["instrument"] not in blocked:
                    proposed.append(Order(row["instrument"], difference))
        decisions = self.risk.review(proposed, state, view)
        for decision in decisions:
            self._record(decision, session, target_session, view.price.get(decision.order.instrument))
        return len(decisions)

    def _record(self, decision: Decision, session: date, target_session: date, price: Optional[float]) -> None:
        rejected = decision.outcome == "REJECTED"
        self.db.add(
            "orders",
            portfolio_id=self.id,
            decision_session=str(session),
            target_session=str(target_session),
            instrument=decision.order.instrument,
            requested=decision.order.shares,
            approved=decision.shares,
            direction="RISK_ARTIRAN" if decision.order.shares > 0 else "RISK_AZALTAN",
            outcome=decision.outcome,
            status="REDDEDILDI" if rejected else "BEKLIYOR",
            reference_price=price,
            reasons=json.dumps([reason.code for reason in decision.reasons]),
            explanation=decision.explanation,
            recorded_at=stamp(self.now),
        )

    def blockers(self, session: date) -> Optional[str]:
        """Return why the session cannot be processed for this portfolio, or ``None``."""
        texts = [self.context.incomplete(session)]
        if texts[0] is None:
            waiting = self.db.rows(
                "SELECT instrument FROM orders WHERE portfolio_id = ? AND status = 'BEKLIYOR'", [self.id]
            )
            codes = sorted({*self.holdings(), *(row["instrument"] for row in waiting)})
            texts = [self.context.jump(code, session) for code in codes]
        found = [text for text in texts if text]
        return " ".join(found) or None

    def process(self, session: date) -> int:
        """Process one session completely or not at all. Return the number of proposed orders."""
        with self.db.transaction():
            self.settle(session)
            self.corporate_actions(session)
            self.fill(session)
            self.value(session)
            following = self.clock.session(self.clock.after(session))
            if session != self.clock.latest_ready(self.now) or self.now >= following.opens:
                self.db.audit(self.now, "bot", "geç işlenen seans", {"portfolio": self.id, "session": str(session)})
                return 0
            blocked = self.context.jumps_since(date.fromisoformat(self.row["first_session"]), session)
            return self.decide(session, blocked)


def run_cycle(
    db: Database, context: MarketContext, now: datetime, *, models: Path, registry: ModelRegistry
) -> CycleResult:
    """Bring every portfolio of the market up to the last finished session, as far as the data allow."""
    result = CycleResult(context.code)
    newest = context.clock.latest_ready(now)
    latest = db.one("SELECT max(at) AS at FROM audit")
    if latest and latest["at"] and stamp(now + timedelta(hours=1)) < latest["at"]:
        raise RuntimeError("Bilgisayarın saati son kayıttan geride; saat düzeltilmeden işlem yapılmaz")
    reached: List[Optional[date]] = []
    for row in active_portfolios(db, context.code):
        try:
            portfolio = _Portfolio(db, row, context, now, models, registry)
            session = portfolio.next_session()
            while session <= newest:
                problem = portfolio.blockers(session)
                if problem:
                    result.waiting.append(problem)
                    db.data_event(now, context.code, session, "BEKLENIYOR", problem, str(row["id"]))
                    break
                result.orders += portfolio.process(session)
                result.processed += 1
                session = context.clock.after(session)
        except IntegrityError as problem:
            result.waiting.append(str(problem))
            with db.transaction():
                DatabaseHalt(db, str(row["id"]), now).trip(str(problem))
        except ValueError as problem:  # this portfolio cannot go on, the others can
            result.waiting.append(f"{row['name']}: {problem}")
        last = db.one("SELECT max(session) AS s FROM valuations WHERE portfolio_id = ?", [row["id"]])
        reached.append(date.fromisoformat(last["s"]) if last and last["s"] else None)
    if reached and all(reached):
        result.session = min(day for day in reached if day is not None)
    result.waiting = sorted(set(result.waiting))
    return result
