"""Long-only daily portfolio simulation on raw prices.

Qlib's exchange works on adjusted prices and models neither settlement nor price
steps, so rules that depend on real prices and real cash are simulated here.
``tests/bist/test_simulator.py`` checks that both agree when those rules are off.

A decision made after the close of one session is filled at the open of the next
one at the earliest. Order of events in a session: settled cash arrives, corporate
actions take effect, a new decision replaces the old one, sales, purchases,
valuation at the close. Orders that cannot be filled completely are continued in
the following sessions until the next decision.
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Mapping, Optional, Tuple

import numpy as np
import pandas as pd

from qlib_bist.data import MarketData
from qlib_bist.markets import MarketSpec

_EPSILON = 1e-9


@dataclass(frozen=True)
class Assumptions:
    """Everything a result depends on besides prices and decisions. Report it with the result."""

    currency: str
    capital: float
    commission: float  # fraction of the traded value, each side
    slippage: float  # fraction of the price, each side, always unfavourable
    source: str
    max_position: float = 0.10  # share of the portfolio, applied when a decision is made
    max_participation: float = 0.01  # share of the average daily volume that one day's order may reach
    volume_window: int = 20  # sessions, all before the trade
    wait_for_settlement: bool = True  # buy only with settled cash
    whole_shares: bool = True

    def __post_init__(self) -> None:
        if not (0 <= self.commission < 1 and 0 <= self.slippage < 1 and self.capital > 0):
            raise ValueError("Costs must be fractions from 0 to 1 and the capital positive")
        if not (0 < self.max_position <= 1 and self.max_participation > 0 and self.volume_window > 0):
            raise ValueError("max_position must be in (0, 1]; participation and window must be positive")


_SOURCE = "assumed by the user on 2026-12-28, not a verified broker tariff"
ASSUMPTIONS: Mapping[str, Assumptions] = {
    "US": Assumptions("USD", 10_000, commission=0.001, slippage=0.0005, source=_SOURCE),
    "BIST": Assumptions("TRY", 100_000, commission=0.00205, slippage=0.0005, source=_SOURCE),
}


@dataclass(frozen=True)
class MarketHistory:
    """Raw prices as one table per field: sessions in rows, instruments in columns."""

    market: MarketSpec
    open: pd.DataFrame
    close: pd.DataFrame
    volume: pd.DataFrame
    share_ratio: pd.DataFrame  # shares after the event per share before; 1 without an event
    cash: pd.DataFrame  # dividends, and the theoretical value of subscription rights, per share before the event
    limit: Optional[pd.DataFrame]  # largest allowed daily change as a fraction
    last_day: Mapping[str, date]  # last session of delisted instruments


def market_history(data: MarketData) -> MarketHistory:
    """Arrange a snapshot for simulation. Mergers and demergers are refused because they need judgement."""
    calendar = data.trading_calendar.to_pandas()
    sessions = pd.Index(sorted(calendar.loc[calendar["session_type"] != "closed", "date"]))
    prices = data.daily_prices.to_pandas()
    table = {
        name: prices.pivot(index="date", columns="instrument_id", values=name).reindex(sessions).astype("float64")
        for name in ("open", "close", "volume")
    }
    codes = table["close"].columns
    ratio = pd.DataFrame(1.0, index=sessions, columns=codes)
    cash = pd.DataFrame(0.0, index=sessions, columns=codes)
    previous = table["close"].ffill().shift(1)
    for event in data.corporate_actions.to_pandas().sort_values(["ex_date", "action_id"]).itertuples():
        position = sessions.searchsorted(event.ex_date)  # an ex-date without a session applies to the next one
        if event.instrument_id not in codes or position == len(sessions):
            continue
        cell = (sessions[position], event.instrument_id)
        if event.action_type in ("split", "bonus_issue"):
            ratio.loc[cell] *= event.share_ratio
        elif event.action_type == "cash_dividend":
            cash.loc[cell] += event.cash_per_share
        elif event.action_type == "rights_issue":
            # The holder is assumed to sell the rights at their theoretical value.
            new = event.share_ratio - 1
            after = (previous.loc[cell] + event.subscription_price * new) / event.share_ratio
            cash.loc[cell] += max(0.0, previous.loc[cell] - after)
        else:
            raise ValueError(f"{event.action_type} of {event.instrument_id} cannot be simulated")
    limit = None
    if data.market.has_price_limits:
        limit = pd.DataFrame(np.nan, index=sessions, columns=codes)
        limits = data.price_limits.to_pandas()
        for member in data.market_segments.to_pandas().itertuples():
            for rule in limits[limits["segment"] == member.segment].itertuples():
                begin = max(member.valid_from, rule.valid_from)
                ends = [end for end in (member.valid_to, rule.valid_to) if end is not None and not pd.isna(end)]
                if member.instrument_id in codes:
                    inside = (sessions >= begin) & (sessions < min(ends, default=date.max))
                    limit.loc[inside, member.instrument_id] = rule.limit_ratio
    listing = data.instruments.to_pandas().sort_values("valid_from").groupby("instrument_id").last()
    last_day = {}
    for code in codes:
        if pd.notna(listing.loc[code, "valid_to"]):
            last_day[code] = table["close"][code].last_valid_index()
    return MarketHistory(data.market, table["open"], table["close"], table["volume"], ratio, cash, limit, last_day)


@dataclass(frozen=True)
class SimulationResult:
    """Outcome of ``simulate``. Amounts are in the market's currency."""

    assumptions: Assumptions
    account: pd.Series  # value at each close; the first entry is the capital before the first session
    invested: pd.Series  # share of the account that is in shares
    trades: pd.DataFrame  # date, instrument, shares (negative: sale), price, commission, slippage
    dividends: float
    notes: Tuple[str, ...] = field(default=())

    @property
    def costs(self) -> float:
        """Commission plus slippage, including rounding to the price step."""
        return float(self.trades["commission"].sum() + self.trades["slippage"].sum())

    @property
    def turnover(self) -> float:
        """Total traded value."""
        return float((self.trades["shares"].abs() * self.trades["price"]).sum())


def price_step(market: MarketSpec, price: np.ndarray) -> np.ndarray:
    """Return the price step that applies at each price."""
    starts, steps = np.array(market.price_steps).T
    return steps[np.maximum(np.searchsorted(starts, price + _EPSILON, side="right") - 1, 0)]


def round_price(market: MarketSpec, price: np.ndarray, *, up: bool) -> np.ndarray:
    """Round to a valid price in the given direction."""
    known = np.nan_to_num(price)
    step = price_step(market, known)
    units = np.ceil(known / step - 1e-6) if up else np.floor(known / step + 1e-6)
    return np.where(np.isnan(price), np.nan, np.round(units * step, 6))


def simulate(
    history: MarketHistory, decisions: pd.DataFrame, assumptions: Assumptions, start: date, end: date
) -> SimulationResult:
    """Follow target weights from ``start`` to ``end``.

    ``decisions`` has one row per decision, indexed by the session after whose
    close it was made, with target weights in the columns. Missing weights mean 0.
    """
    if assumptions.currency != history.market.currency:
        raise ValueError(f"Assumptions are in {assumptions.currency}, prices in {history.market.currency}")
    if not decisions.index.is_unique or (decisions.fillna(0) < 0).any(axis=None):
        raise ValueError("Decisions need unique dates and must not contain short positions")
    if (decisions.sum(axis=1) > 1 + _EPSILON).any():
        raise ValueError("Weights must not add up to more than 1; borrowing is not simulated")
    unknown = set(decisions.columns) - set(history.close.columns)
    if unknown:
        raise ValueError(f"No prices for {sorted(unknown)}")

    market, sessions, codes = history.market, history.close.index, history.close.columns
    first, last = sessions.searchsorted(start), sessions.searchsorted(end, side="right") - 1
    if first < 1 or last < first:
        raise ValueError("The period needs at least one session, and one before it")
    opens, closes = history.open.to_numpy(), history.close.to_numpy()
    ratios, dividends = history.share_ratio.to_numpy(), history.cash.to_numpy()
    limits = None if history.limit is None else history.limit.to_numpy()
    # Average volume before each session, in shares of that session.
    share_factor = history.share_ratio.cumprod()
    # Last known close, in shares of the current session even if a split fell into a halt.
    known_close = ((history.close * share_factor).ffill() / share_factor).to_numpy()
    average = (history.volume / share_factor).rolling(assumptions.volume_window, min_periods=1).mean().shift(1)
    capacity = (average * share_factor).fillna(0).to_numpy() * assumptions.max_participation
    weights = decisions.reindex(columns=codes).fillna(0.0).clip(upper=assumptions.max_position)
    made_at = dict(zip(sessions.get_indexer(weights.index), weights.to_numpy()))
    if -1 in made_at:
        raise ValueError("Decisions must be dated on trading sessions")
    delisted = {sessions.get_loc(day): code for code, day in history.last_day.items() if day is not None}

    lot = market.lot_size if assumptions.whole_shares else None
    whole = (lambda shares: np.floor(shares / lot + 1e-6) * lot) if lot else (lambda shares: shares)
    shares, target = np.zeros(len(codes)), np.zeros(len(codes))
    cash, due = assumptions.capital, {}  # due: session number -> amount that settles then
    received, trades, notes = 0.0, [], []
    account = [assumptions.capital]
    invested = [0.0]

    def pay_in(amount: float, now: int) -> None:
        nonlocal cash
        days = market.settlement_on(sessions[now]) if assumptions.wait_for_settlement else 0
        if days:
            due[now + days] = due.get(now + days, 0.0) + amount
        else:
            cash += amount

    for now in range(first, last + 1):
        cash += due.pop(now, 0.0)
        reference = known_close[now - 1]
        if (ratios[now] != 1).any() or dividends[now].any():
            income = float(shares @ dividends[now])
            received += income
            if income:
                pay_in(income, now)
            reference = (reference - dividends[now]) / ratios[now]
            exact = shares * ratios[now]
            shares, target = whole(exact), whole(target * ratios[now])
            fraction = float((exact - shares) @ np.nan_to_num(reference))
            if fraction > _EPSILON:
                pay_in(fraction, now)
        if now - 1 in made_at:
            value = float(shares @ np.nan_to_num(reference)) + cash + sum(due.values())
            with np.errstate(divide="ignore", invalid="ignore"):
                target = whole(np.nan_to_num(made_at[now - 1] * value / reference, posinf=0.0))

        tradable = ~np.isnan(opens[now]) & (capacity[now] > 0)
        price = {
            side: round_price(market, opens[now] * (1 + sign * assumptions.slippage), up=sign > 0)
            for side, sign in (("buy", 1), ("sell", -1))
        }
        can_buy = can_sell = tradable
        if limits is not None:
            highest = round_price(market, reference * (1 + limits[now]), up=False)
            lowest = round_price(market, reference * (1 - limits[now]), up=True)
            # At the limit there is usually nobody on the other side.
            can_buy = tradable & ~(opens[now] >= highest - _EPSILON)
            can_sell = tradable & ~(opens[now] <= lowest + _EPSILON)
            price = {"buy": np.fmin(price["buy"], highest), "sell": np.fmax(price["sell"], lowest)}

        wanted = target - shares
        most = whole(capacity[now])
        sold = np.where(can_sell, np.minimum(np.maximum(-wanted, 0), most), 0.0)
        bought = np.where(can_buy, np.minimum(np.maximum(wanted, 0), most), 0.0)
        if sold.any():
            proceeds = float(sold @ np.nan_to_num(price["sell"])) * (1 - assumptions.commission)
            pay_in(proceeds, now)
        if bought.any():
            needed = float(bought @ np.nan_to_num(price["buy"])) * (1 + assumptions.commission)
            if needed > cash:
                bought = whole(bought * max(cash, 0.0) / needed)
            cash -= float(bought @ np.nan_to_num(price["buy"])) * (1 + assumptions.commission)
        shares = shares + bought - sold
        for side, amounts, sign in (("sell", sold, -1), ("buy", bought, 1)):
            for column in np.flatnonzero(amounts > _EPSILON):
                fill = price[side][column]
                trades.append(
                    {
                        "date": sessions[now],
                        "instrument": codes[column],
                        "shares": sign * amounts[column],
                        "price": fill,
                        "commission": amounts[column] * fill * assumptions.commission,
                        "slippage": amounts[column] * (fill - opens[now][column]) * sign,
                    }
                )
        if now in delisted:
            column = codes.get_loc(delisted[now])
            if shares[column]:
                notes.append(f"{delisted[now]} was delisted while held; valued at its last price")
                pay_in(float(shares[column] * closes[now][column]), now)
            shares[column] = target[column] = 0.0
        in_shares = float(shares @ np.nan_to_num(known_close[now]))
        account.append(in_shares + cash + sum(due.values()))
        invested.append(in_shares / account[-1])

    index = sessions[first - 1 : last + 1]
    columns = ["date", "instrument", "shares", "price", "commission", "slippage"]
    return SimulationResult(
        assumptions=assumptions,
        account=pd.Series(account, index=index),
        invested=pd.Series(invested, index=index),
        trades=pd.DataFrame(trades, columns=columns),
        dividends=received,
        notes=tuple(notes),
    )
