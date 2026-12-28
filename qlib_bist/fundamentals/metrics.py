"""Ratios from figures that were public at one moment.

A metric without all of its inputs is empty and says why. Nothing is estimated,
carried over from another basis or converted between currencies.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable, Dict, Optional, Tuple

import pandas as pd
import pyarrow as pa

from .facts import as_known, days_between

_MAX_AGE = 550  # days since the closing date after which a report no longer describes the company


@dataclass(frozen=True)
class Metric:
    """A value, or the reason why there is none."""

    value: Optional[float]
    note: str = ""


class _Missing(Exception):
    pass


Basis = Tuple[bool, Optional[date], str]  # consolidated, purchasing power date, currency


class _Reports:
    """Figures of one company on one basis."""

    def __init__(self, table: pd.DataFrame, basis: Basis, end: date) -> None:
        consolidated, power, currency = basis
        same_power = table["purchasing_power_date"].isna() if power is None else table["purchasing_power_date"] == power
        self.table = table[(table["consolidated"] == consolidated) & same_power & (table["currency"] == currency)]
        self.end = end

    def closing(self, item: str) -> float:
        rows = self.table[(self.table["item"] == item) & (self.table["period_end"] == self.end)]
        if rows.empty:
            raise _Missing(f"{item} was not reported for {self.end}")
        return float(rows["value"].iloc[-1])

    def _period(self, item: str, end: date, days: Tuple[int, int]) -> Optional[pd.Series]:
        rows = self.table[(self.table["item"] == item) & (self.table["period_end"] == end)]
        fitting = [row for _, row in rows.iterrows() if days[0] <= days_between(row["period_start"], end) <= days[1]]
        return fitting[-1] if fitting else None

    def year(self, item: str, end: Optional[date] = None) -> float:
        """Return the twelve months up to ``end``, directly or as last year + this year so far - same part last year."""
        end = end or self.end
        full = self._period(item, end, (350, 380))
        if full is not None:
            return float(full["value"])
        if item == "eps":
            raise _Missing("eps of parts of a year cannot be added up")
        rows = self.table[(self.table["item"] == item) & (self.table["period_end"] == end)]
        if rows.empty:
            raise _Missing(f"{item} was not reported for the period up to {end}")
        part = min((row for _, row in rows.iterrows()), key=lambda row: row["period_start"])
        length = days_between(part["period_start"], end)
        last_year = self._period(item, part["period_start"] - timedelta(days=1), (350, 380))
        before = [
            row
            for _, row in self.table[self.table["item"] == item].iterrows()
            if abs((end - row["period_end"]).days - 365) <= 7
            and abs(days_between(row["period_start"], row["period_end"]) - length) <= 7
        ]
        if last_year is None or not before:
            raise _Missing(f"{item}: twelve months cannot be formed on one basis")
        return float(last_year["value"] + part["value"] - before[-1]["value"])

    def growth(self, item: str) -> float:
        now = self.year(item)
        ends = {end for end in self.table["period_end"] if abs((self.end - end).days - 365) <= 7}
        for end in sorted(ends, reverse=True):
            try:
                before = self.year(item, end)
            except _Missing:
                continue
            if before <= 0:
                raise _Missing(f"{item} a year earlier was not positive, so growth has no meaning")
            return now / before - 1
        raise _Missing(f"{item} a year earlier is not available on the same basis")


def _ratio(top: float, bottom: float, what: str) -> float:
    if bottom <= 0:
        raise _Missing(f"{what} is not positive")
    return top / bottom


def compute_metrics(
    facts: pa.Table,
    instrument: str,
    moment: datetime,
    *,
    price: Optional[float] = None,
    price_currency: Optional[str] = None,
    share_ratio: float = 1.0,
) -> Dict[str, Metric]:
    """Return the metrics of one company from what was public at ``moment``.

    ``price`` is the raw share price at that time. ``share_ratio`` is the number
    of shares today per share at the closing date; pass it if there was a split or
    bonus issue in between, or every price ratio will be wrong. The newest closing date is
    used, consolidated figures before others, and inflation-adjusted ones before
    others. All figures of a metric share that basis.
    """
    table = as_known(facts, moment)
    table = table[table["instrument_id"] == instrument]
    # A balance sheet marks a complete report; single figures alone do not.
    balance = table[table["item"] == "total_assets"]
    if balance.empty:
        return {"report": Metric(None, "no balance sheet had been published")}
    end = balance["period_end"].max()
    if (moment.date() - end).days > _MAX_AGE:
        return {"report": Metric(None, f"the newest report, for {end}, is too old")}
    newest = balance[balance["period_end"] == end].copy()
    newest["adjusted"] = newest["purchasing_power_date"].notna()
    # The first statement in its own purchasing power, not the restated comparison figure of a later year.
    newest["power"] = newest["purchasing_power_date"].map(lambda d: 0 if d is None or pd.isna(d) else d.toordinal())
    chosen = newest.sort_values(["consolidated", "adjusted", "power"], ascending=[False, False, True]).iloc[0]
    power = chosen["purchasing_power_date"] if chosen["adjusted"] else None
    r = _Reports(table, (bool(chosen["consolidated"]), power, chosen["currency"]), end)

    def market_cap() -> float:
        if price is None or not price > 0:
            raise _Missing("no share price")
        if price_currency != chosen["currency"]:
            raise _Missing(f"price in {price_currency}, report in {chosen['currency']}")
        return price * r.closing("shares_outstanding") * share_ratio

    def enterprise_value() -> float:
        return market_cap() + r.closing("debt") - r.closing("cash")

    def return_on(top: str, bottom: str) -> Callable[[], float]:
        return lambda: _ratio(r.year(top), r.closing(bottom), bottom)

    def margin(item: str) -> Callable[[], float]:
        return lambda: _ratio(r.year(item), r.year("revenue"), "revenue")

    formulas: Dict[str, Callable[[], float]] = {
        "revenue": lambda: r.year("revenue"),
        "revenue_growth": lambda: r.growth("revenue"),
        "net_income": lambda: r.year("net_income"),
        "earnings_growth": lambda: r.growth("net_income"),
        "eps": lambda: r.year("eps"),
        "operating_cash_flow": lambda: r.year("operating_cash_flow"),
        "free_cash_flow": lambda: r.year("operating_cash_flow") - r.year("capital_expenditure"),
        "total_assets": lambda: r.closing("total_assets"),
        "total_liabilities": lambda: r.closing("total_liabilities"),
        "equity": lambda: r.closing("equity"),
        "debt": lambda: r.closing("debt"),
        "gross_margin": margin("gross_profit"),
        "operating_margin": margin("operating_profit"),
        "net_margin": margin("net_income"),
        "return_on_equity": return_on("net_income", "equity"),
        "return_on_assets": return_on("net_income", "total_assets"),
        "debt_to_equity": lambda: _ratio(r.closing("debt"), r.closing("equity"), "equity"),
        "market_cap": market_cap,
        "price_to_earnings": lambda: _ratio(market_cap(), r.year("net_income"), "net income"),
        "price_to_book": lambda: _ratio(market_cap(), r.closing("equity"), "equity"),
        "enterprise_value": enterprise_value,
        "ev_to_sales": lambda: _ratio(enterprise_value(), r.year("revenue"), "revenue"),
        "ev_to_ebitda": lambda: _ratio(
            enterprise_value(),
            r.year("operating_profit") + r.year("depreciation"),
            "operating profit plus depreciation",
        ),
    }
    basis = f"closing date {end}, {chosen['currency']}, {'consolidated' if chosen['consolidated'] else 'separate'}"
    basis += f", purchasing power of {power}" if power else ", not adjusted for inflation"
    if bool(table["is_synthetic"].any()):
        basis = f"SYNTHETIC DATA; {basis}"
    result = {"report": Metric(None, basis)}
    for name, formula in formulas.items():
        try:
            result[name] = Metric(formula())
        except _Missing as problem:
            result[name] = Metric(None, str(problem))
    return result
