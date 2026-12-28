"""Model statuses. No model of this project is validated."""

from dataclasses import fields, replace
from datetime import date

import numpy as np
import pytest

from qlib_bist.models.governance import (
    Evidence,
    ModelRegistry,
    Requirements,
    Status,
    assess,
    corrected_p_value,
    is_exploratory,
    population_stability,
)

MODEL = "ridge-0123456789ab"
PERFECT = Evidence(
    unbiased_real_data=True,
    holdout_sessions=300,
    holdout_untouched=True,
    rank_ic_t=3.5,
    trials=7,
    excess_low=0.01,
    includes_costs=True,
    sharpe=1.0,
    benchmark_sharpe=0.6,
    positive_period_share=0.8,
    drift=0.1,
    forward_sessions=130,
    forward_excess=0.02,
)


def test_eligibility_needs_every_requirement():
    assert assess(MODEL, PERFECT).eligible and len(assess(MODEL, PERFECT).checks) == 10
    for field in fields(Evidence):
        assert not assess(MODEL, replace(PERFECT, **{field.name: None})).eligible, field.name
    assert assess(MODEL, Evidence()).missing == [c.requirement for c in assess(MODEL, PERFECT).checks]


@pytest.mark.parametrize(
    "change, requirement",
    [
        ({"unbiased_real_data": False}, "data quality"),
        ({"holdout_untouched": False}, "out-of-sample performance"),
        ({"holdout_sessions": 251}, "out-of-sample performance"),
        ({"trials": 500}, "multiple testing"),
        ({"trials": 0}, "multiple testing"),
        ({"rank_ic_t": 1.6}, "statistical uncertainty"),
        ({"excess_low": -0.001}, "benchmark-relative performance"),
        ({"includes_costs": False}, "transaction costs"),
        ({"sharpe": 0.5}, "risk-adjusted returns"),
        ({"sharpe": -0.1, "benchmark_sharpe": -0.5}, "risk-adjusted returns"),
        ({"positive_period_share": 0.5}, "model stability"),
        ({"drift": 0.3}, "drift"),
        ({"drift": float("nan")}, "drift"),
        ({"forward_sessions": 100}, "forward paper trading"),
        ({"forward_excess": -0.01}, "forward paper trading"),
    ],
)
def test_each_requirement(change, requirement):
    assert requirement in assess(MODEL, replace(PERFECT, **change)).missing


def test_registry(tmp_path):
    registry = ModelRegistry(tmp_path / "models" / "registry.jsonl")
    assert registry.status(MODEL) is Status.UNVALIDATED  # unknown models are never better than that
    registry.record(MODEL, Status.EXPERIMENTAL, "first try")
    with pytest.raises(ValueError, match="cannot become"):
        registry.record(MODEL, Status.VALIDATED, "skip", eligibility=assess(MODEL, PERFECT))
    registry.record(MODEL, Status.UNVALIDATED, "tested")
    with pytest.raises(ValueError, match="needs an eligibility report"):
        registry.record(MODEL, Status.VALIDATED, "looks good")
    with pytest.raises(ValueError, match="needs an eligibility report"):
        registry.record(MODEL, Status.VALIDATED, "other", eligibility=assess("ridge-ffffffffffff", PERFECT))
    with pytest.raises(ValueError, match="drift"):
        registry.record(MODEL, Status.VALIDATED, "no", eligibility=assess(MODEL, replace(PERFECT, drift=None)))
    registry.record(MODEL, Status.VALIDATED, "all met", eligibility=assess(MODEL, PERFECT))
    registry.record(MODEL, Status.SUSPENDED, "drift")
    with pytest.raises(ValueError, match="cannot become"):
        registry.record(MODEL, Status.VALIDATED, "back", eligibility=assess(MODEL, PERFECT))
    registry.record(MODEL, Status.RETIRED, "replaced")
    for status in Status:
        with pytest.raises(ValueError):
            registry.record(MODEL, status, "again", eligibility=assess(MODEL, PERFECT))
    assert [entry["status"] for entry in registry.history(MODEL)] == [
        "EXPERIMENTAL",
        "UNVALIDATED",
        "VALIDATED",
        "SUSPENDED",
        "RETIRED",
    ]


def test_the_seen_test_period_is_exploratory():
    assert is_exploratory("US", date(2021, 1, 1), date(2021, 6, 30))
    assert is_exploratory("US", date(2019, 1, 1), date(2030, 1, 1))
    assert not is_exploratory("US", date(2026, 12, 29), date(2027, 12, 31))
    assert not is_exploratory("US", date(2013, 1, 1), date(2020, 12, 31))


def test_statistics():
    assert corrected_p_value(1.96, 1) == pytest.approx(0.025, abs=1e-4)
    assert corrected_p_value(1.96, 7) == pytest.approx(0.175, abs=1e-3)
    assert corrected_p_value(0, 7) == 1
    random = np.random.default_rng(0)
    old = random.normal(size=5000)
    assert population_stability(old, random.normal(size=5000)) < 0.02
    assert population_stability(old, random.normal(1, 1, 5000)) > Requirements().max_drift
    with pytest.raises(ValueError):
        population_stability(old, [])
