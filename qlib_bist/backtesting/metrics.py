"""Performance figures and information coefficients, with a measure of their uncertainty."""

from typing import Dict, Optional

import numpy as np
import pandas as pd

from .simulator import SimulationResult


def newey_west_t(values: pd.Series, lags: int) -> float:
    """Return the t-statistic of the mean, allowing for correlation up to ``lags`` observations apart.

    Forward returns over h sessions overlap, so daily values are not independent.
    An ordinary t-test would overstate the evidence.
    """
    sample = values.dropna().to_numpy(dtype="float64")
    count = len(sample)
    if count <= lags + 1:
        return float("nan")
    deviation = sample - sample.mean()
    variance = deviation @ deviation / count
    for lag in range(1, lags + 1):
        variance += 2 * (1 - lag / (lags + 1)) * (deviation[lag:] @ deviation[:-lag]) / count
    return float(sample.mean() / np.sqrt(variance / count)) if variance > 0 else float("nan")


def information_coefficients(prediction: pd.Series, outcome: pd.Series, horizon: int) -> Dict[str, float]:
    """Compare predictions with outcomes across instruments, separately for each day.

    Both series are indexed by (datetime, instrument). ``ic`` is the mean Pearson
    and ``rank_ic`` the mean Spearman correlation.
    """
    frame = pd.DataFrame({"prediction": prediction, "outcome": outcome}).dropna()
    days = frame.groupby(level="datetime")
    enough = days["prediction"].transform("size") >= 5
    frame = frame[enough]
    result: Dict[str, float] = {}
    for name, table in (("ic", frame), ("rank_ic", frame.groupby(level="datetime").rank())):
        centred = table - table.groupby(level="datetime").transform("mean")
        grouped = centred.groupby(level="datetime")
        covariance = (centred["prediction"] * centred["outcome"]).groupby(level="datetime").sum()
        spread = np.sqrt(
            grouped["prediction"].agg(lambda x: (x**2).sum()) * grouped["outcome"].agg(lambda x: (x**2).sum())
        )
        daily = (covariance / spread.where(spread > 1e-12)).dropna()
        result[name] = float(daily.mean())
        result[f"{name}_t"] = newey_west_t(daily, horizon)
        result["days"] = float(len(daily))
    return result


def performance(
    result: SimulationResult, benchmark: Optional[pd.Series] = None, *, block: int = 21, seed: int = 0
) -> Dict[str, float]:
    """Return net figures. ``benchmark`` is another account over the same sessions.

    Ratios use a risk-free rate of 0 and 252 sessions a year. The interval for the
    yearly excess return comes from a bootstrap of blocks, which keeps short-term
    dependence between days.
    """
    account = result.account
    returns = account.pct_change().iloc[1:]
    years = len(returns) / 252
    downside = np.sqrt((returns.clip(upper=0) ** 2).mean())
    figures = {
        "net_return": float(account.iloc[-1] / account.iloc[0] - 1),
        "annual_return": float((account.iloc[-1] / account.iloc[0]) ** (1 / years) - 1),
        "max_drawdown": float((account / account.cummax() - 1).min()),
        "sharpe": float(returns.mean() / returns.std() * np.sqrt(252)) if returns.std() > 0 else float("nan"),
        "sortino": float(returns.mean() / downside * np.sqrt(252)) if downside > 0 else float("nan"),
        "annual_turnover": result.turnover / float(account.mean()) / years,
        "costs": result.costs,
        "average_invested": float(result.invested.iloc[1:].mean()),
    }
    if benchmark is not None:
        if not benchmark.index.equals(account.index):
            raise ValueError("The benchmark must cover the same sessions")
        excess = (returns - benchmark.pct_change().iloc[1:]).to_numpy()
        figures["annual_excess"] = float(excess.mean() * 252)
        spread = excess.std(ddof=1) * np.sqrt(252)
        figures["information_ratio"] = figures["annual_excess"] / spread if spread > 0 else float("nan")
        block = min(block, len(excess))
        random = np.random.default_rng(seed)
        starts = random.integers(0, len(excess), size=(2000, int(np.ceil(len(excess) / block))))
        cumulative = np.concatenate(([0.0], np.cumsum(np.concatenate((excess, excess[:block])))))
        means = (cumulative[starts + block] - cumulative[starts]).sum(axis=1) / (starts.shape[1] * block)
        figures["excess_low"], figures["excess_high"] = (np.quantile(means, (0.025, 0.975)) * 252).tolist()
    return figures
