"""End-to-end smoke test of Qlib on synthetic data. No results are meaningful."""

import numpy as np
import pandas as pd
import pytest


@pytest.fixture(scope="module")
def market(tmp_path_factory):
    """A random-walk market written in Qlib's binary format."""
    root = tmp_path_factory.mktemp("synthetic")
    calendar = pd.bdate_range("2024-01-01", periods=80)
    span = f"{calendar[0]:%Y-%m-%d}\t{calendar[-1]:%Y-%m-%d}"
    symbols = [f"SYN{i}" for i in range(4)]
    (root / "calendars").mkdir()
    (root / "calendars" / "day.txt").write_text("\n".join(calendar.strftime("%Y-%m-%d")) + "\n")
    (root / "instruments").mkdir()
    (root / "instruments" / "all.txt").write_text("".join(f"{symbol}\t{span}\n" for symbol in symbols))
    random = np.random.default_rng(0)
    for symbol in symbols:
        close = 50 * np.exp(np.cumsum(random.normal(0, 0.01, len(calendar))))
        change = np.concatenate(([0.0], close[1:] / close[:-1] - 1))
        fields = {"close": close, "change": change, "volume": np.full(80, 1e6), "factor": np.ones(80)}
        directory = root / "features" / symbol.lower()
        directory.mkdir(parents=True)
        for field, values in fields.items():
            np.concatenate(([0], values)).astype("<f4").tofile(directory / f"{field}.day.bin")
    return root


@pytest.fixture(scope="module")
def runtime(market, tmp_path_factory):
    from qlib_bist.config import RuntimePaths, init_qlib

    paths = RuntimePaths(tmp_path_factory.mktemp("var"))
    init_qlib(market, paths=paths)
    return paths


def test_missing_data_directory_is_an_error(tmp_path):
    from qlib_bist.config import init_qlib

    with pytest.raises(FileNotFoundError):
        init_qlib(tmp_path / "missing")


def test_expression_engine(runtime):
    from qlib.data import D

    frame = D.features(["SYN0"], ["$close", "Mean($close, 5)", "Ref($close, 1)"])
    assert len(frame) == 80
    np.testing.assert_allclose(frame.iloc[10, 1], frame["$close"].iloc[6:11].mean(), rtol=1e-5)
    np.testing.assert_allclose(frame.iloc[10, 2], frame["$close"].iloc[9], rtol=1e-6)


def test_backtest_engine_accounts_for_costs(runtime):
    from qlib.backtest import backtest
    from qlib.contrib.strategy import TopkDropoutStrategy
    from qlib.data import D

    signal = D.features(D.instruments("all"), ["$close"])["$close"]
    report, _ = backtest(
        start_time="2024-02-01",
        end_time="2024-03-29",
        strategy=TopkDropoutStrategy(signal=signal, topk=2, n_drop=1),
        executor={
            "class": "SimulatorExecutor",
            "module_path": "qlib.backtest.executor",
            "kwargs": {"time_per_step": "day", "generate_portfolio_metrics": True},
        },
        benchmark="SYN0",
        account=100_000,
        exchange_kwargs={"open_cost": 0.002, "close_cost": 0.002, "min_cost": 0},
    )
    metrics = report["1day"][0]
    assert metrics["total_turnover"].iloc[-1] > 0
    np.testing.assert_allclose(metrics["total_cost"].iloc[-1], 0.002 * metrics["total_turnover"].iloc[-1], rtol=1e-6)


def test_experiments_stay_in_the_runtime_directory(runtime, tmp_path, monkeypatch):
    from qlib.workflow import R

    monkeypatch.chdir(tmp_path)
    frame = pd.DataFrame({"score": [0.1, 0.2]})
    with R.start(experiment_name="smoke"):
        R.log_metrics(value=1.5)
        R.save_objects(**{"score.pkl": frame})
        recorder = R.get_recorder()
    assert recorder.list_metrics()["value"] == 1.5
    pd.testing.assert_frame_equal(recorder.load_object("score.pkl"), frame)
    assert runtime.tracking_db.is_file()
    assert list(runtime.artifacts.rglob("score.pkl"))
    assert not (tmp_path / "mlruns").exists()


def test_runs_do_not_record_source_changes_arguments_or_environment(runtime, monkeypatch):
    from qlib.workflow import R

    monkeypatch.setattr("sys.argv", ["run.py", "--password=hunter2"])
    monkeypatch.setenv("_QLIB_PRIVATE", "hunter2")
    with R.start(experiment_name="privacy"):
        R.log_params(topk=5)
        recorder = R.get_recorder()
    assert recorder.list_params() == {"topk": "5"}
    assert recorder.list_artifacts() == []
    assert "hunter2" not in str(recorder.list_tags())
    assert b"hunter2" not in b"".join(p.read_bytes() for p in runtime.root.rglob("*") if p.is_file())


@pytest.mark.parametrize("params", [{"api_key": "x"}, {"db.password": "x"}, {"source": "https://me:pw@example.com"}])
def test_credentials_are_refused(runtime, params):
    from qlib.workflow import R

    from qlib_bist.config.tracking import SensitiveValueError

    with R.start(experiment_name="privacy"):
        for record in (R.log_params, R.set_tags):
            with pytest.raises(SensitiveValueError):
                record(**params)
        R.log_params(tokenizer="allowed")


def test_unrestricted_artifact_loading_is_disabled_on_every_path(runtime):
    from qlib.workflow import R

    from qlib_bist.config.tracking import LocalRecorder

    with R.start(experiment_name="trust"):
        R.save_objects(**{"a.pkl": [1]})
        active = R.get_recorder()
    experiment = R.get_exp(experiment_name="trust", create=False)
    recorders = [
        active,
        experiment.get_recorder(recorder_id=active.id, create=False),
        experiment.get_recorder(recorder_name=active.name, create=False),
        *experiment.list_recorders().values(),
        *R.list_experiments()["trust"].list_recorders(rtype="list"),
    ]
    assert len(recorders) == 5
    for recorder in recorders:
        assert type(recorder) is LocalRecorder
        assert recorder.load_object("a.pkl") == [1]
        with pytest.raises(ValueError, match="disabled"):
            recorder.load_object("a.pkl", trusted=True)


def test_qlib_reads_parquet(tmp_path):
    from qlib.data.dataset.loader import StaticDataLoader

    index = pd.MultiIndex.from_product(
        [pd.date_range("2024-01-01", periods=3), ["SYN0"]], names=["datetime", "instrument"]
    )
    frame = pd.DataFrame({("feature", "close"): [1.0, 2.0, 3.0]}, index=index)
    frame.to_parquet(tmp_path / "data.parquet")
    pd.testing.assert_frame_equal(StaticDataLoader(str(tmp_path / "data.parquet")).load(), frame)
