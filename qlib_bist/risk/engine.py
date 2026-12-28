"""Review of every paper order before it is simulated.

The engine does not know why an order was proposed: it sees neither predictions
nor signals. It can reduce or reject any order, and it rejects whatever it cannot
check. Purchases need every limit; sales only reduce risk, so they are stopped
only by a halt, by missing prices or by lack of volume. There is no borrowing and
no short selling. Limits are checked at the last close; the fill at the next open
can differ, so a limit is not a guaranteed maximum loss, and neither is a stop order.

Texts for the user are in Turkish.
"""

import math
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from qlib_bist.backtesting import Assumptions, MarketHistory
from qlib_bist.markets import MarketSpec

from .halt import HaltSwitch
from .limits import PROFILES, RiskProfile

_YEAR = 252


@dataclass(frozen=True)
class Order:
    """A proposed paper order. Negative ``shares`` are a sale."""

    instrument: str
    shares: float


@dataclass(frozen=True)
class Reason:
    """Why an order was changed or rejected."""

    code: str
    message: str


@dataclass(frozen=True)
class Decision:
    """Outcome for one order. ``shares`` is what may be simulated."""

    order: Order
    shares: float
    reasons: Tuple[Reason, ...]
    estimated_cost: float  # commission and slippage, in the currency of the market

    @property
    def outcome(self) -> str:
        if self.shares == 0:
            return "REJECTED"
        return "ACCEPTED" if self.shares == self.order.shares else "REDUCED"

    @property
    def explanation(self) -> str:
        head = {"REJECTED": "Emir reddedildi", "REDUCED": "Emir küçültüldü", "ACCEPTED": "Emir kabul edildi"}
        text = (
            f"{head[self.outcome]} ({self.order.instrument}): istenen {self.order.shares:g}, izin {self.shares:g} adet."
        )
        return " ".join([text, *(reason.message for reason in self.reasons)])


@dataclass(frozen=True)
class MarketView:
    """What is known after the close of ``session``. Build it with ``market_view``."""

    market: MarketSpec
    session: date
    price: Mapping[str, float]  # last raw close
    price_age: Mapping[str, int]  # sessions since that close
    average_volume: Mapping[str, float]  # shares a day
    returns: pd.DataFrame  # daily, adjusted for splits: sessions in rows, instruments in columns
    sectors: Mapping[str, str]


@dataclass(frozen=True)
class PortfolioState:
    """A paper account after the close of a session, before the next orders."""

    settled_cash: float
    unsettled_cash: float  # proceeds of sales that have not arrived yet; cannot be spent
    shares: Mapping[str, float]
    account: pd.Series  # account value at the close of each earlier session
    traded_today: float = 0.0  # value already traded in this round


@dataclass(frozen=True)
class RiskReport:
    """Measured risk of the account. ``None`` means that it could not be measured."""

    value: Optional[float]
    cash_share: Optional[float]
    positions: Mapping[str, float] = field(default_factory=dict)
    sectors: Mapping[str, float] = field(default_factory=dict)
    drawdown: Optional[float] = None
    daily_return: Optional[float] = None
    volatility: Optional[float] = None  # yearly, of the current holdings
    highest_correlation: Optional[float] = None  # between two holdings
    warnings: Tuple[Reason, ...] = ()


def market_view(history: MarketHistory, session: date, sectors: Mapping[str, str], *, window: int = 120) -> MarketView:
    """Summarise prices up to ``session``. Later prices are never looked at."""
    end = history.close.index.get_loc(session) + 1
    close, volume = history.close.iloc[:end], history.volume.iloc[:end]
    factor = history.share_ratio.iloc[:end].cumprod()
    adjusted = close * factor
    known = close.notna().to_numpy()
    price, age = {}, {}
    for column, code in enumerate(close.columns):
        rows = np.flatnonzero(known[:, column])
        if len(rows):
            last = rows[-1]
            # In shares of today, even if a split fell into a halt.
            price[code] = float(adjusted.iloc[last, column] / factor.iloc[-1, column])
            age[code] = end - 1 - int(last)
    shares_today = (volume / factor).iloc[-20:].mean() * factor.iloc[-1]
    returns = (adjusted / adjusted.shift(1) - 1).iloc[-window:]
    average = {code: float(value) for code, value in shares_today.items() if pd.notna(value)}
    return MarketView(history.market, session, price, age, average, returns, dict(sectors))


def _percent(value: float) -> str:
    return f"%{value * 100:.1f}".replace(".", ",")


def _positive(value: Optional[float]) -> bool:
    return value is not None and math.isfinite(value) and value > 0


class RiskEngine:
    """Checks orders of one account in one market."""

    def __init__(
        self,
        costs: Assumptions,
        profile: RiskProfile = PROFILES["balanced"],
        halt: Optional[HaltSwitch] = None,
    ) -> None:
        self.costs, self.profile, self.halt = costs, profile, halt

    def assess(self, state: PortfolioState, view: MarketView) -> RiskReport:
        """Measure the account and activate the halt if the drawdown limit is broken."""
        p, warnings = self.profile, []
        held = {code: amount for code, amount in state.shares.items() if amount}
        bad = [code for code in sorted(held) if self._price_problem(code, view)]
        amounts = (state.settled_cash, state.unsettled_cash, state.traded_today, *held.values())
        if bad or not all(math.isfinite(amount) and amount >= 0 for amount in amounts):
            subject = ", ".join(bad) or "hesap"
            text = f"Portföy değeri hesaplanamadı: {subject} için geçerli veya güncel bilgi yok."
            return RiskReport(None, None, warnings=(Reason("unknown_value", text),))
        values = {code: amount * view.price[code] for code, amount in held.items()}
        cash = state.settled_cash + state.unsettled_cash
        value = cash + sum(values.values())
        if not _positive(value):
            return RiskReport(None, None, warnings=(Reason("unknown_value", "Portföy değeri sıfır veya negatif."),))
        weights = {code: amount / value for code, amount in values.items()}
        sectors: Dict[str, float] = {}
        for code, weight in weights.items():
            name = view.sectors.get(code, "?")
            sectors[name] = sectors.get(name, 0.0) + weight
        past = state.account.dropna()
        drawdown = value / max(value, float(past.max())) - 1 if len(past) else 0.0
        daily = value / float(past.iloc[-1]) - 1 if len(past) else 0.0

        def warn(code: str, message: str) -> None:
            warnings.append(Reason(code, message))

        for code, weight in weights.items():
            if weight > p.max_position:
                warn("position", f"{code} ağırlığı {_percent(weight)}; sınır {_percent(p.max_position)}.")
        for name, weight in sectors.items():
            if name == "?":
                warn("unknown_sector", "Bazı hisselerin sektörü bilinmiyor.")
            elif weight > p.max_sector:
                warn("sector", f"{name} sektörü {_percent(weight)}; sınır {_percent(p.max_sector)}.")
        if cash / value < p.min_cash:
            warn("cash", f"Nakit oranı {_percent(cash / value)}; en az {_percent(p.min_cash)} olmalı.")
        if daily <= -p.daily_loss_limit:
            warn("daily_loss", f"Günlük kayıp {_percent(-daily)}; sınır {_percent(p.daily_loss_limit)}. Alım yapılmaz.")
        if drawdown <= -p.max_drawdown:
            text = f"Zirveden düşüş {_percent(-drawdown)}; sınır {_percent(p.max_drawdown)}. Alım yapılmaz."
            warn("drawdown", text)
            if self.halt is not None:
                self.halt.trip(text)
        volatility, highest = None, None
        if weights and set(weights) <= set(view.returns.columns):
            table = view.returns[list(weights)].dropna()
            if len(table) >= p.history:
                volatility = float((table @ pd.Series(weights)).std() * np.sqrt(_YEAR))
                if len(weights) > 1:
                    pairs = table.corr().to_numpy()[np.triu_indices(len(weights), 1)]
                    highest = float(np.nanmax(pairs)) if np.isfinite(pairs).any() else None
        if volatility is not None and volatility > p.max_volatility:
            warn("volatility", f"Portföy oynaklığı yıllık {_percent(volatility)}; eşik {_percent(p.max_volatility)}.")
        return RiskReport(value, cash / value, weights, sectors, drawdown, daily, volatility, highest, tuple(warnings))

    def review(self, orders: Sequence[Order], state: PortfolioState, view: MarketView) -> List[Decision]:
        """Decide on a list of orders. Sales are considered first; each decision counts for the next one.

        Proceeds of sales are unsettled, so they cannot pay for purchases of the same round.
        """
        if self.costs.currency != view.market.currency:
            raise ValueError(f"Costs are in {self.costs.currency}, prices in {view.market.currency}")
        decisions: List[Optional[Decision]] = [None] * len(orders)
        seen = set()
        for index in sorted(range(len(orders)), key=lambda i: (orders[i].shares > 0, i)):
            order = orders[index]
            if order.instrument in seen:
                allowed, reasons = 0.0, [Reason("duplicate", "Aynı hisse için birden fazla emir var.")]
            else:
                allowed, reasons = self._decide(order, state, view)
            seen.add(order.instrument)
            cost = 0.0
            if allowed:
                price = view.price[order.instrument]
                traded = abs(allowed) * price
                cost = traded * (self.costs.commission + self.costs.slippage)
                shares = {**state.shares, order.instrument: state.shares.get(order.instrument, 0.0) + allowed}
                state = replace(
                    state,
                    shares=shares,
                    settled_cash=state.settled_cash - (traded + cost if allowed > 0 else 0.0),
                    unsettled_cash=state.unsettled_cash + (traded - cost if allowed < 0 else 0.0),
                    traded_today=state.traded_today + traded,
                )
            decisions[index] = Decision(order, allowed, tuple(reasons), cost)
        return [decision for decision in decisions if decision is not None]

    def orders_for(self, targets: Mapping[str, float], state: PortfolioState, view: MarketView) -> List[Order]:
        """Size orders that move the account to target weights. They still have to pass ``review``."""
        value = self.assess(state, view).value
        if value is None:
            return []
        orders = []
        for code in sorted({*targets, *(c for c, amount in state.shares.items() if amount)}):
            held = state.shares.get(code, 0.0)
            weight = targets.get(code, 0.0)
            if weight and self._price_problem(code, view):
                orders.append(Order(code, float(view.market.lot_size)))  # rejected by review, with the reason
                continue
            wanted = self._whole(weight * value / view.price[code], view) if weight else 0.0
            if wanted != held:
                orders.append(Order(code, wanted - held))
        return orders

    def _price_problem(self, code: str, view: MarketView) -> Optional[Reason]:
        if not _positive(view.price.get(code)) or code not in view.price_age:
            return Reason("missing_price", f"{code} için fiyat verisi yok.")
        if view.price_age[code] > self.profile.max_price_age:
            return Reason("stale_price", f"{code} fiyatı {view.price_age[code]} seans eski.")
        return None

    @staticmethod
    def _whole(shares: float, view: MarketView) -> float:
        lot = view.market.lot_size
        return float(math.floor(shares / lot + 1e-9) * lot)

    def _decide(self, order: Order, state: PortfolioState, view: MarketView) -> Tuple[float, List[Reason]]:
        code, p = order.instrument, self.profile
        if self.halt is not None and self.halt.reason is not None:
            return 0.0, [Reason("halted", f"Acil durdurma etkin: {self.halt.reason}")]
        lot = view.market.lot_size
        if not math.isfinite(order.shares) or order.shares == 0 or order.shares % lot:
            return 0.0, [Reason("invalid", f"Emir miktarı {lot} adedin sıfırdan farklı bir katı olmalı.")]
        problem = self._price_problem(code, view)
        if problem:
            return 0.0, [problem]
        price, held = view.price[code], state.shares.get(code, 0.0)
        volume = view.average_volume.get(code)
        if not _positive(volume):
            return 0.0, [Reason("missing_volume", f"{code} için işlem hacmi bilinmiyor.")]
        most = self._whole(volume * p.max_participation, view)
        liquidity = Reason(
            "liquidity", f"Emir, ortalama günlük hacmin {_percent(p.max_participation)} payını aşamaz ({most:g} adet)."
        )
        if order.shares < 0:
            if -order.shares > held:
                return 0.0, [Reason("short_sale", f"Açığa satış yapılmaz; eldeki miktar {held:g} adet.")]
            # Round towards a smaller sale.
            return (order.shares, []) if -order.shares <= most else (-most if most else 0.0, [liquidity])

        report = self.assess(state, view)
        if report.value is None:
            return 0.0, list(report.warnings)
        stops = [reason for reason in report.warnings if reason.code in ("drawdown", "daily_loss")]
        if stops:
            return 0.0, stops
        sector = view.sectors.get(code)
        if not sector:
            return 0.0, [Reason("unknown_sector", f"{code} için sektör bilgisi yok.")]
        if "?" in report.sectors:
            return 0.0, [Reason("unknown_sector", "Portföydeki bazı hisselerin sektörü bilinmiyor.")]
        if code not in view.returns.columns or view.returns[code].count() < p.history:
            return 0.0, [Reason("short_history", f"{code} için en az {p.history} günlük getiri gerekli.")]

        value, own = report.value, report.positions.get(code, 0.0)
        volatility = float(view.returns[code].std() * np.sqrt(_YEAR))
        position = p.max_position * min(1.0, p.max_volatility / volatility) if volatility > 0 else p.max_position
        group = own
        for other, weight in report.positions.items():
            if other == code:
                continue
            both = view.returns[[code, other]].dropna() if other in view.returns.columns else pd.DataFrame()
            correlation = both.corr().iloc[0, 1] if len(both) >= p.history else float("nan")
            if not correlation <= p.max_correlation:  # an unknown correlation counts as high
                group += weight
        unit = price * (1 + self.costs.slippage) * (1 + self.costs.commission)
        cash = state.settled_cash + state.unsettled_cash
        shrunk = f" (oynaklık {_percent(volatility)} olduğu için düşürüldü)" if position < p.max_position else ""
        limits = [
            ("position", (position - own) * value / price, f"Hisse sınırı {_percent(position)}{shrunk}."),
            (
                "sector",
                (p.max_sector - report.sectors.get(sector, 0.0)) * value / price,
                f"{sector} sektörü sınırı {_percent(p.max_sector)}.",
            ),
            (
                "correlation",
                (p.max_sector - group) * value / price,
                f"Birlikte hareket eden hisseler toplamı {_percent(p.max_sector)} sınırını aşamaz.",
            ),
            ("cash", (cash - p.min_cash * value) / unit, f"En az {_percent(p.min_cash)} nakit kalmalı."),
            ("settlement", state.settled_cash / unit, "Alım yalnızca takası tamamlanmış nakitle yapılır."),
            ("order_size", p.max_order * value / price, f"Tek emir sınırı {_percent(p.max_order)}."),
            (
                "turnover",
                (p.max_daily_turnover * value - state.traded_today) / price,
                f"Günlük işlem hacmi sınırı {_percent(p.max_daily_turnover)}.",
            ),
        ]
        allowed, reasons = order.shares, []
        for name, limit, message in limits:
            limit = max(0.0, self._whole(limit, view))
            if limit < order.shares:
                reasons.append(Reason(name, message))
                allowed = min(allowed, limit)
        if most < order.shares:
            reasons.append(liquidity)
            allowed = min(allowed, most)
        return allowed, reasons
