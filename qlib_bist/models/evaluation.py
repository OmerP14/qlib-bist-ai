"""Choice of models on validation years, and one evaluation on untouched test years."""

from dataclasses import asdict, replace
from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import pandas as pd

from qlib_bist.backtesting import Assumptions, MarketHistory, information_coefficients, performance, simulate
from qlib_bist.strategies.decisions import INVESTED, equal_weights, schedule, top_weights

from .features import label_name
from .regressors import CANDIDATES, ModelSpec, excess
from .walk_forward import walk_forward

TOP = 10  # with at most 10% per share, ten shares are the fewest that can fill the portfolio
MONTH = 21  # sessions between decisions of the simple rules
# Single inputs shown next to the models. With a universe chosen by hindsight, they
# can look good for the wrong reason, and a model may have learnt no more than that.
REFERENCES = ("MOM_12_1", "VOLATILITY_120")
_OFFSETS = 5  # start days tried for each model, because a single schedule can be lucky


def select(
    panel: pd.DataFrame,
    horizons: Sequence[int],
    years: Sequence[int],
    data: Mapping[str, str],
    candidates: Sequence[ModelSpec] = CANDIDATES,
) -> Dict[str, Any]:
    """Rank all candidates by their rank IC in the validation years. Profit plays no part."""
    trials, chosen = [], {}
    for horizon in horizons:
        outcome = excess(panel[label_name(horizon)])
        results = []
        for spec in candidates:
            prediction, _ = walk_forward(spec, panel, horizon, years, data)
            results.append((spec, information_coefficients(prediction, outcome, horizon)))
            trials.append({"model": spec.name, "horizon": horizon, **results[-1][1]})
        best: Dict[str, Tuple[ModelSpec, float]] = {}
        for spec, figures in results:
            if spec.family not in best or figures["rank_ic"] > best[spec.family][1]:
                best[spec.family] = (spec, figures["rank_ic"])
        chosen[str(horizon)] = {
            "families": {family: asdict(spec) for family, (spec, _) in best.items()},
            "primary": max(best, key=lambda family: best[family][1]),
        }
    return {"validation_years": list(years), "data": dict(data), "trials": trials, "chosen": chosen}


def spec_from(stored: Mapping[str, Any]) -> ModelSpec:
    return ModelSpec(stored["family"], tuple((key, value) for key, value in stored["settings"]))


def predict_test_years(
    panel: pd.DataFrame, selection: Mapping[str, Any], years: Sequence[int]
) -> Tuple[pd.DataFrame, List[Dict[str, Any]]]:
    """Return predictions of the chosen models for the test years, and their information coefficients."""
    if min(years) <= max(selection["validation_years"]):
        raise ValueError("Test years must come after the validation years")
    predictions, quality = {}, []
    for horizon, chosen in selection["chosen"].items():
        outcome = excess(panel[label_name(int(horizon))])
        for family, stored in chosen["families"].items():
            name = f"{family} {horizon}d"
            spec = spec_from(stored)
            predictions[name], _ = walk_forward(spec, panel, int(horizon), years, selection["data"])
            by_year = predictions[name].groupby(predictions[name].index.get_level_values("datetime").year)
            quality.append(
                {
                    "name": name,
                    "settings": spec.name,
                    "primary": chosen["primary"] == family,
                    **information_coefficients(predictions[name], outcome, int(horizon)),
                    "rank_ic_by_year": {
                        str(year): information_coefficients(part, outcome, int(horizon))["rank_ic"]
                        for year, part in by_year
                    },
                }
            )
        tested = pd.Index(next(iter(predictions.values())).index)
        for name in REFERENCES:
            figures = information_coefficients(panel.loc[tested, name], outcome, int(horizon))
            quality.append({"name": f"input {name} {horizon}d", "settings": "no model", "primary": False, **figures})
    return pd.DataFrame(predictions), quality


def _table(series: pd.Series) -> pd.DataFrame:
    """Sessions in rows and instruments in columns, with plain dates as in ``MarketHistory``."""
    table = series.unstack("instrument")
    table.index = [day.date() for day in table.index]
    return table


def compare_strategies(
    history: MarketHistory,
    panel: pd.DataFrame,
    predictions: pd.DataFrame,
    assumptions: Assumptions,
    *,
    benchmark: Optional[str] = None,
    top: int = TOP,
) -> List[Dict[str, Any]]:
    """Simulate the models and simple rules over the days of ``predictions`` with the same assumptions.

    ``*_vs_equal`` compares with the equal-weight portfolio of the same shares,
    which has the same survivorship bias. That is the fairer comparison;
    ``benchmark`` is a tradable fund and does not have that bias.
    """
    sessions = list(history.close.index)
    scores = {name: _table(predictions[name]) for name in predictions}
    days = next(iter(scores.values())).index
    first, last = days[0], days[-1]
    start: date = sessions[sessions.index(first) + 1]
    measures = {name: _table(panel.loc[predictions.index, name]) for name in ("MOM_12_1", "TREND_200")}
    monthly = [day for day in schedule(days, first, last, MONTH) if day < last]
    available = measures["TREND_200"]

    def run(decisions: pd.DataFrame, options: Assumptions = assumptions) -> Any:
        return simulate(history, decisions, options, start, last)

    results = {
        "equal weight, monthly": run(equal_weights(available, monthly)),
        "equal weight, buy and hold": run(equal_weights(available, monthly[:1])),
        f"momentum 12-1, top {top}": run(top_weights(measures["MOM_12_1"], monthly, top)),
        "above 200-day average": run(equal_weights(available, monthly, available > 0)),
    }
    if benchmark is not None:
        fund = pd.DataFrame({benchmark: [INVESTED]}, index=[first])
        results[f"{benchmark}, buy and hold"] = run(fund, replace(assumptions, max_position=1.0))
    spread: Dict[str, List[float]] = {}
    for name, table in scores.items():
        horizon = int(name.rsplit(" ", 1)[1][:-1])
        returns = []
        for offset in range(0, horizon, max(1, horizon // _OFFSETS)):
            when = [day for day in schedule(days, first, last, horizon, offset) if day < last]
            result = run(top_weights(table, when, top))
            results.setdefault(name, result)  # the schedule without offset is the main one
            returns.append(performance(result)["annual_return"])
        spread[name] = [min(returns), max(returns)]
    equal = results["equal weight, monthly"].account
    rows = []
    for name, result in results.items():
        relative = performance(result, equal)
        row = {"name": name, **{k: v for k, v in relative.items() if "excess" not in k and k != "information_ratio"}}
        row.update({f"{k}_vs_equal": relative[k] for k in ("annual_excess", "excess_low", "excess_high")})
        if benchmark is not None:
            against = performance(result, results[f"{benchmark}, buy and hold"].account)
            row.update({f"{k}_vs_fund": against[k] for k in ("annual_excess", "excess_low", "excess_high")})
        if name in spread:
            row["annual_return_by_start_day"] = spread[name]
        rows.append({**row, "notes": list(result.notes)})
    return rows


def evidence(quality: Mapping[str, Any], years: Sequence[int]) -> str:
    """Say in one sentence what the test period showed for a model."""
    t = quality["rank_ic_t"]
    verdict = "distinguishable from chance" if t > 2 else "NOT distinguishable from chance"
    return f"Test {min(years)}-{max(years)}: rank IC {quality['rank_ic']:+.3f}, t = {t:.1f}, {verdict}"
