"""End-to-end smoke test of Qlib on synthetic data. No results are meaningful."""

import numpy as np
import pandas as pd
import pytest


@pytest.fixture(scope="module")
def runtime(tmp_path_factory):
    """Qlib running on the invented market, after the complete import and export pipeline."""
    from synthetic_market import build, synthetic_rows

    from qlib_bist.config import RuntimePaths, init_qlib
    from qlib_bist.data import export_qlib, save_snapshot

    paths = RuntimePaths(tmp_path_factory.mktemp("var"))
    save_snapshot(build(synthetic_rows()), paths.snapshots, "smoke")
    manifest = init_qlib(export_qlib(paths.snapshots, "smoke", paths.qlib_data), paths=paths)
    assert manifest["is_synthetic"]
    return paths


def test_missing_data_directory_is_an_error(tmp_path):
    from qlib_bist.config import init_qlib

    with pytest.raises(FileNotFoundError):
        init_qlib(tmp_path / "missing")


def test_other_qlib_data_is_refused(tmp_path):
    from qlib_bist.config import init_qlib
    from qlib_bist.data import ExportError

    with pytest.raises(ExportError, match="not written by export_qlib"):
        init_qlib(tmp_path)


def test_expression_engine(runtime):
    from qlib.data import D

    frame = D.features(["I-PLAIN"], ["$close", "Mean($close, 5)", "Ref($close, 1)"])
    assert len(frame) == len(D.calendar()) == 63
    np.testing.assert_allclose(frame.iloc[10, 1], frame["$close"].iloc[6:11].mean(), rtol=1e-5)
    np.testing.assert_allclose(frame.iloc[10, 2], frame["$close"].iloc[9], rtol=1e-6)


def test_backtest_engine_accounts_for_costs(runtime):
    from qlib.backtest import backtest
    from qlib.contrib.strategy import TopkDropoutStrategy
    from qlib.data import D

    signal = D.features(D.instruments("all"), ["$close"])["$close"]
    report, _ = backtest(
        start_time="2024-02-01",
        end_time="2024-03-28",
        strategy=TopkDropoutStrategy(signal=signal, topk=2, n_drop=1),
        executor={
            "class": "SimulatorExecutor",
            "module_path": "qlib.backtest.executor",
            "kwargs": {"time_per_step": "day", "generate_portfolio_metrics": True},
        },
        benchmark="I-PLAIN",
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
    assert recorder.list_tags()["data_label"].startswith("SYNTHETIC DATA")
    assert recorder.list_tags()["data_market"] == "BIST"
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
