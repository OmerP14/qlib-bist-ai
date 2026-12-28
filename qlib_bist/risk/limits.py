"""Risk profiles for simulated portfolios.

Position, sector and cash limits were chosen by the user. The other values are
assumptions of this project. None of them is an investment recommendation.
"""

from dataclasses import dataclass
from typing import Mapping

import pandas as pd


@dataclass(frozen=True)
class RiskProfile:
    """Limits as fractions of the account value unless stated otherwise. Copy with ``dataclasses.replace``."""

    name: str
    max_position: float
    max_sector: float  # also the limit for a group of strongly correlated shares
    min_cash: float
    max_drawdown: float  # from the highest account value; no purchases below it, and the halt is triggered
    daily_loss_limit: float  # since the previous close; no purchases for the rest of the day
    max_order: float
    max_daily_turnover: float  # purchases and sales of one day
    max_volatility: float  # yearly; above it, the position limit shrinks in proportion
    max_participation: float = 0.01  # share of the average daily volume
    max_correlation: float = 0.8  # of daily returns; above it, shares count as one group
    max_price_age: int = 0  # sessions since the last price
    history: int = 60  # sessions needed to measure volatility and correlation

    def __post_init__(self) -> None:
        fractions = (
            self.max_position,
            self.max_sector,
            self.max_drawdown,
            self.daily_loss_limit,
            self.max_order,
            self.max_daily_turnover,
            self.max_participation,
            self.max_correlation,
        )
        if not all(0 < value <= 1 for value in fractions) or not 0 <= self.min_cash < 1:
            raise ValueError("Limits must be fractions from 0 to 1")
        if self.max_position > self.max_sector:
            raise ValueError("The position limit cannot exceed the sector limit")
        if not self.max_volatility > 0 or self.max_price_age < 0 or self.history < 20:
            raise ValueError("Volatility must be positive, the price age not negative and the history at least 20")


PROFILES: Mapping[str, RiskProfile] = {
    "conservative": RiskProfile(
        "conservative",
        max_position=0.05,
        max_sector=0.20,
        min_cash=0.20,
        max_drawdown=0.10,
        daily_loss_limit=0.02,
        max_order=0.05,
        max_daily_turnover=0.20,
        max_volatility=0.40,
    ),
    "balanced": RiskProfile(
        "balanced",
        max_position=0.10,
        max_sector=0.30,
        min_cash=0.10,
        max_drawdown=0.15,
        daily_loss_limit=0.03,
        max_order=0.10,
        max_daily_turnover=0.40,
        max_volatility=0.60,
    ),
    "aggressive_research": RiskProfile(
        "aggressive_research",
        max_position=0.15,
        max_sector=0.40,
        min_cash=0.05,
        max_drawdown=0.25,
        daily_loss_limit=0.05,
        max_order=0.15,
        max_daily_turnover=0.60,
        max_volatility=0.80,
    ),
}


def limit_weights(weights: pd.DataFrame, sectors: Mapping[str, str], profile: RiskProfile) -> pd.DataFrame:
    """Reduce target weights to the position, sector and cash limits, for use with ``simulate``.

    What is cut stays in cash. A share without a known sector is not bought.
    """
    if (weights < 0).any(axis=None):
        raise ValueError("Short positions are not allowed")
    groups = pd.Series({code: sectors.get(code) for code in weights.columns}, dtype="object")
    limited = weights.fillna(0.0).clip(upper=profile.max_position) * groups.notna().astype(float)
    totals = limited.T.groupby(groups.fillna("")).transform("sum").T
    limited = limited * (profile.max_sector / totals.where(totals > profile.max_sector)).fillna(1.0)
    total = limited.sum(axis=1)
    most = 1 - profile.min_cash
    return limited.mul((most / total.where(total > most)).fillna(1.0), axis=0)
