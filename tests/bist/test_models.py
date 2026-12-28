"""Features, walk-forward validation, models and signals on invented prices. No result describes a real market."""

import json
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest
from synthetic_market import SOURCE, build, synthetic_rows

from qlib_bist.config import RuntimePaths, init_qlib
from qlib_bist.data import export_qlib, save_snapshot
from qlib_bist.data.calendars import us_calendar
from qlib_bist.markets import get_market

START, END = date(2010, 1, 1), date(2014, 6, 30)
CODES = [f"S{n:02d}" for n in range(24)]
SPLIT = date(2013, 3, 4)
ANNOUNCED = datetime(2013, 2, 1, tzinfo=timezone.utc)
LATE = ("S23", date(2013, 1, 2))  # listed later than the others


def random_market(end=END, split=True, seed=1):
    """Independent random walks: nothing can be predicted, so any apparent skill would be a leak."""
    calendar = us_calendar(get_market("US"), START, END, provenance_id=SOURCE).to_pylist()
    sessions = [row["date"] for row in calendar if row["session_type"] != "closed"]
    random, rows = np.random.default_rng(seed), synthetic_rows()
    prices = []
    for code in CODES:
        steps = random.normal(0, 0.015, (len(sessions), 2))
        closes = 50 * np.exp(np.cumsum(steps.sum(axis=1)))
        opens = closes / np.exp(steps[:, 1])
        volumes = random.integers(1_000_000, 3_000_000, len(sessions))
        for day, opening, close, volume in zip(sessions, opens, closes, volumes):
            if day > end or (code == LATE[0] and day < LATE[1]):
                continue
            ratio = 4 if split and code == CODES[0] and day >= SPLIT else 1
            prices.append(
                {
                    "instrument_id": code,
                    "date": day,
                    "open": opening / ratio,
                    "high": max(opening, close) * 1.002 / ratio,
                    "low": min(opening, close) * 0.998 / ratio,
                    "close": close / ratio,
                    "volume": int(volume) * ratio,
                    "turnover": None,
                    "provenance_id": SOURCE,
                }
            )
    share = {**rows["instruments"][0], "exchange": "XNYS", "valid_to": None}
    return {
        **rows,
        "instruments": [
            {**share, "instrument_id": c, "symbol": c, "valid_from": LATE[1] if c == LATE[0] else START} for c in CODES
        ],
        "daily_prices": prices,
        "trading_calendar": [row for row in calendar if row["date"] <= end],
        "corporate_actions": [
            {
                **rows["corporate_actions"][0],
                "instrument_id": CODES[0],
                "ex_date": SPLIT,
                "share_ratio": 4.0,
                "announced_at": ANNOUNCED,
            }
        ]
        * split,
        "index_membership": [],
        "market_segments": [],
        "price_limits": [],
    }


def prepare(root, rows, name="r"):
    paths = RuntimePaths(root)
    data = build(rows, "US")
    save_snapshot(data, paths.snapshots, name)
    init_qlib(export_qlib(paths.snapshots, name, paths.qlib_data), paths=paths)
    return paths, data


@pytest.fixture(scope="module")
def panel(tmp_path_factory):
    from qlib_bist.models.features import build_panel

    prepare(tmp_path_factory.mktemp("models"), random_market())
    return build_panel(CODES, (5, 20))


def test_later_prices_change_no_input(panel, tmp_path):
    from qlib_bist.models.features import build_panel
    from qlib_bist.models.panel import input_names

    cut = date(2013, 6, 28)
    prepare(tmp_path, random_market(end=cut))
    earlier = build_panel(CODES, (5, 20))
    inputs = input_names(panel)
    assert len(inputs) == 157 + 12 + 12 + 4
    same_days = panel.loc[: pd.Timestamp(cut)]
    pd.testing.assert_frame_equal(earlier[inputs], same_days[inputs])
    # Labels must be the opposite: unknown at the end of the shorter data.
    assert earlier["label_5"].unstack().iloc[-6:].isna().all(axis=None)
    assert same_days["label_5"].unstack().iloc[-6:].notna().all(axis=None)


def test_a_split_changes_neither_inputs_nor_labels(panel, tmp_path):
    from qlib_bist.models.features import build_panel

    prepare(tmp_path, random_market(split=False))
    without = build_panel(CODES[:1], (5, 20))
    skip = [name for name in panel if name.startswith(("RANK_", "RELATIVE_"))]  # these need the other shares
    with_split = panel.xs(CODES[0], level="instrument").drop(columns=skip)
    without = without.xs(CODES[0], level="instrument").drop(columns=skip)
    np.testing.assert_allclose(with_split, without, rtol=2e-2, atol=2e-3)


def test_labels_start_at_the_next_open(panel):
    prices = pd.DataFrame(random_market(split=False)["daily_prices"]).pivot(
        index="date", columns="instrument_id", values="open"
    )
    day = panel.index.get_level_values("datetime").unique()[100]
    now = prices.index.get_loc(day.date())
    expected = prices.iloc[now + 21] / prices.iloc[now + 1] - 1
    actual = panel.loc[day, "label_20"]
    np.testing.assert_allclose(actual, expected[actual.index], rtol=1e-3, atol=1e-5)


def test_short_histories_are_left_out(panel):
    first = panel.groupby(level="instrument").apply(lambda x: x.index.get_level_values("datetime").min())
    sessions = pd.DataFrame(random_market()["daily_prices"]).query("instrument_id == 'S23'")["date"].tolist()
    assert first["S23"].date() == sessions[252]
    assert np.isfinite(panel.drop(columns=["label_5", "label_20"]).to_numpy()).mean() > 0.999


@pytest.mark.parametrize("horizon", [5, 20])
def test_training_labels_end_before_the_predicted_year(panel, horizon):
    from qlib_bist.models.walk_forward import folds

    days = list(panel.index.get_level_values("datetime").unique())
    for fold in folds(days, [2013, 2014], horizon):
        # The last training label ends on the session before the predicted year: no overlap, and no data wasted.
        label_ends = days.index(fold.training[-1]) + horizon + 1
        assert label_ends == days.index(fold.prediction[0]) - 1
    with pytest.raises(ValueError, match="Too little data"):
        list(folds(days, [2012], horizon))


def test_preprocessing_learns_from_training_data_only():
    from qlib_bist.models.regressors import Preprocessor

    training = np.array([[1.0, 5.0], [2.0, 5.0], [3.0, 5.0], [np.nan, 5.0]])
    fitted = Preprocessor().fit(training)
    state = {key: value.copy() for key, value in fitted.state.items()}
    result = fitted.transform(np.array([[1e9, 1e9], [np.nan, np.nan]]))
    assert all(np.array_equal(state[key], fitted.state[key]) for key in state)
    assert np.abs(result).max() < 2 and result[1, 0] == 0  # outliers limited, gaps at the median, constants ignored


def spec_for(family):
    from qlib_bist.models.regressors import CANDIDATES

    return next(spec for spec in CANDIDATES if spec.family == family)


@pytest.mark.parametrize("family", ["linear", "ridge", "random_forest", "hist_gradient_boosting"])
def test_training_is_reproducible_finds_real_signals_and_no_false_ones(panel, family):
    from qlib_bist.backtesting import information_coefficients
    from qlib_bist.models.regressors import excess
    from qlib_bist.models.walk_forward import walk_forward

    spec = spec_for(family)
    prediction, models = walk_forward(spec, panel, 5, [2013], {})
    again, repeated = walk_forward(spec, panel, 5, [2013], {})
    pd.testing.assert_series_equal(prediction, again, check_exact=True)
    assert models[0].version == repeated[0].version
    noise = information_coefficients(prediction, excess(panel["label_5"]), 5)
    assert abs(noise["rank_ic_t"]) < 3
    planted = panel.assign(label_5=panel["label_5"] * 0.5 + 0.03 * panel["RANK_VOLUME_TREND"])
    prediction, models = walk_forward(spec, planted, 5, [2013], {})
    found = information_coefficients(prediction, excess(planted["label_5"]), 5)
    assert found["rank_ic_t"] > 5
    assert models[0].version == repeated[0].version  # the version names data by its digest, which is unchanged here


def test_signals(panel):
    from qlib_bist.models.panel import input_names
    from qlib_bist.models.regressors import train
    from qlib_bist.models.signals import DISCLAIMER, as_records, make_signals

    planted = panel.assign(label_5=0.03 * panel["RANK_VOLUME_TREND"])
    level = planted.index.get_level_values("datetime")
    days = level.unique()
    model = train(spec_for("ridge"), planted[level < days[-10]], "label_5", input_names(panel), {})
    rows = planted[level == days[-1]].copy()
    options = dict(market="US", horizon=5, evidence="test", top=5, today=END, findings={})
    signals = make_signals(model, rows, **options)
    assert [s.rank for s in signals] == list(range(1, len(CODES) + 1))
    assert [s.classification for s in signals[:5]] == ["BUY"] * 5
    assert [s.classification for s in signals[-5:]] == ["SELL"] * 5
    assert {s.classification for s in signals[5:-5]} == {"HOLD"}
    assert "VOLUME_TREND" in signals[0].explanation and signals[0].disclaimer == DISCLAIMER
    assert {"symbol", "market", "timestamp", "horizon", "model_version"} <= set(
        json.loads(json.dumps(as_records(signals)))[0]
    )
    assert not any("confidence" in key for key in as_records(signals)[0])

    # A data problem always prevents a recommendation.
    best = signals[0].symbol
    flagged = make_signals(model, rows, **{**options, "findings": {best: "large_price_move"}})
    assert (flagged[0].classification, flagged[0].data_quality) == ("HOLD", "large_price_move")
    old = make_signals(model, rows, **{**options, "today": date(2014, 8, 1)})
    assert {s.classification for s in old} == {"HOLD"} and "days old" in old[0].data_quality
    rows.iloc[0, : len(model.inputs) // 2] = np.nan
    assert (
        "inputs are missing"
        in next(s for s in make_signals(model, rows, **options) if s.symbol == rows.index[0][1]).data_quality
    )
    with pytest.raises(ValueError, match="this session or later"):
        make_signals(model, planted[level == days[5]], **options)


def test_complete_run_with_one_test_only(tmp_path, capsys, monkeypatch):
    from qlib_bist.models import evaluation
    from qlib_bist.models.__main__ import main

    paths, _ = prepare(tmp_path, random_market())
    small = (spec_for("linear"), spec_for("ridge"))
    monkeypatch.setattr(evaluation.select, "__defaults__", (small,))
    monkeypatch.setattr(evaluation, "TOP", 5)
    with pytest.raises(FileNotFoundError):
        main(["evaluate", "r", "--years", "2014", "2014"], paths=paths)
    assert main(["select", "r", "--years", "2013", "2013"], paths=paths) == 0
    with pytest.raises(FileExistsError):
        main(["select", "r", "--years", "2013", "2013"], paths=paths)
    with pytest.raises(ValueError, match="after the validation"):
        main(["evaluate", "r", "--years", "2013", "2014"], paths=paths)
    assert main(["evaluate", "r", "--years", "2014", "2014", "--benchmark", "S01"], paths=paths) == 0
    with pytest.raises(SystemExit):
        main(["evaluate", "r", "--years", "2014", "2014"], paths=paths)
    result = json.loads((paths.research / "r" / "evaluation.json").read_text())
    assert result["label"].startswith("SYNTHETIC DATA") and "not a verified" in result["assumptions"]["source"]
    assert result["model_status"] == "UNVALIDATED" and result["exploratory"] is False  # invented data was never seen
    names = [row["name"] for row in result["strategies"]["whole shares"]]
    assert {"S01, buy and hold", "equal weight, monthly", "above 200-day average", "ridge 20d"} <= set(names)
    assert main(["signals", "r", "--horizon", "5"], paths=paths) == 0
    output = capsys.readouterr().out
    assert "not investment advice" in output and "days old" in output  # prices from 2014 are not current
