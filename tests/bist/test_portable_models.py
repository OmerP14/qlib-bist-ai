"""Model files hold numbers only, are checked on reading, and predict exactly what the original did."""

import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from qlib_bist.config import RuntimePaths
from qlib_bist.data import save_snapshot
from qlib_bist.models.governance import ModelRegistry, Status
from qlib_bist.models.portable import ModelFileError, export_model, import_model
from qlib_bist.models.regressors import CANDIDATES, ModelSpec, register_family, train

INPUTS = ["MOM_12_1", "RET_5", "VOLATILITY_20", "CONSTANT"]
ABOUT = dict(market="US", horizon=5, is_synthetic=True, data="abc", libraries={"numpy": np.__version__})


def make_panel(rows=3000, seed=0):
    random = np.random.default_rng(seed)
    days = pd.bdate_range("2020-01-01", periods=rows // 20)
    index = pd.MultiIndex.from_product([days, [f"S{n:02d}" for n in range(20)]], names=["datetime", "instrument"])
    panel = pd.DataFrame(random.normal(size=(rows, 4)), index=index, columns=INPUTS)
    panel["CONSTANT"] = 1.0
    panel.iloc[::50, 1] = np.nan
    panel["label_5"] = 0.01 * panel["MOM_12_1"] * (panel["VOLATILITY_20"] > 0) + random.normal(0, 0.02, rows)
    return panel.astype("float32")


def fit(family, panel):
    spec = next(spec for spec in CANDIDATES if spec.family == family)
    return train(spec, panel, "label_5", INPUTS, {"sha256": "abc"})


@pytest.fixture(scope="module")
def panel():
    return make_panel()


@pytest.mark.parametrize("family", ["linear", "ridge", "random_forest", "hist_gradient_boosting"])
def test_round_trip(panel, tmp_path, family):
    model, path = fit(family, panel), tmp_path / "m.json"
    digest = export_model(model, path, **ABOUT, sample=panel)
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    copy, about = import_model(path, sha256=digest.upper(), known_inputs=[*INPUTS, "OTHER"])
    fresh = make_panel(seed=1) * 3
    pd.testing.assert_series_equal(copy.predict(fresh), model.predict(fresh), check_exact=family != "linear")
    assert (copy.version, copy.trained_until, copy.inputs) == (model.version, model.trained_until, model.inputs)
    assert about == ABOUT
    assert copy.explain(fresh.iloc[:3]).tolist() == model.explain(fresh.iloc[:3]).tolist()
    # Exporting is deterministic, also from the copy, and never overwrites.
    for number, source in enumerate((fit(family, panel), copy)):
        assert export_model(source, tmp_path / f"{number}.json", **ABOUT, sample=panel) == digest
    with pytest.raises(FileExistsError):
        export_model(model, path, **ABOUT, sample=panel)


def test_other_families_are_not_exported(panel, tmp_path):
    from sklearn.linear_model import Lasso

    register_family("test_only", lambda: Lasso())
    model = train(ModelSpec("test_only"), panel, "label_5", INPUTS, {})
    with pytest.raises(ModelFileError, match="cannot be exported"):
        export_model(model, tmp_path / "x.json", **ABOUT, sample=panel)
    assert not (tmp_path / "x.json").exists()
    with pytest.raises(ValueError, match="built-in"):
        register_family("ridge", Lasso)


@pytest.fixture(scope="module")
def contents(panel, tmp_path_factory):
    result = {}
    for family in ("ridge", "random_forest"):
        path = tmp_path_factory.mktemp("files") / "m.json"
        export_model(fit(family, panel), path, **ABOUT, sample=panel)
        result[family] = path.read_text(encoding="utf-8")
    return result


def load(text, tmp_path):
    path = tmp_path / "changed.json"
    path.write_text(text, encoding="utf-8")
    return import_model(path, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), known_inputs=INPUTS)


def test_a_changed_file_is_refused(contents, tmp_path):
    path = tmp_path / "m.json"
    path.write_text(contents["ridge"], encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    import_model(path, sha256=digest, known_inputs=INPUTS)
    with pytest.raises(ModelFileError, match="not available here"):
        import_model(path, sha256=digest, known_inputs=INPUTS[:2])
    path.write_text(contents["ridge"].replace("ridge", "Ridge", 1), encoding="utf-8")
    with pytest.raises(ModelFileError, match="SHA-256 mismatch"):
        import_model(path, sha256=digest, known_inputs=INPUTS)


def _set(*keys, value):
    def change(content):
        for key in keys[:-1]:
            content = content[key]
        content[keys[-1]] = value

    return change


@pytest.mark.parametrize(
    "family, change",
    [
        ("ridge", _set("format", value="other")),
        ("ridge", _set("extra", value=1)),
        ("ridge", _set("version", value="../../x-0123456789ab")),
        ("ridge", _set("version", value="linear-0123456789ab")),
        ("ridge", _set("spec", "settings", "alpha", value="__import__('os')")),
        ("ridge", _set("inputs", 0, value="label_5")),
        ("ridge", _set("inputs", 0, value="RET_5")),
        ("ridge", _set("estimator", "coefficients", 0, value="1")),
        ("ridge", _set("estimator", "coefficients", 0, value=True)),
        ("ridge", _set("estimator", "coefficients", value=[1.0])),
        ("ridge", _set("estimator", "kind", value="pickle")),
        ("ridge", _set("preprocessor", "spread", 0, value=-1.0)),
        ("ridge", _set("trained_until", value="yesterday-ish")),
        ("ridge", _set("description", "horizon", value=0)),
        ("ridge", _set("description", "is_synthetic", value="no")),
        ("random_forest", _set("estimator", "trees", 0, "left", 0, value=0)),  # would never end
        ("random_forest", _set("estimator", "trees", 0, "right", 0, value=10**6)),
        ("random_forest", _set("estimator", "trees", 0, "right", 0, value=10**30)),
        ("random_forest", _set("estimator", "trees", 0, "feature", 0, value=4)),
        ("random_forest", _set("estimator", "trees", 0, "feature", 0, value=-1)),
        ("random_forest", _set("estimator", "trees", 0, "value", value=[])),
        ("random_forest", _set("estimator", "trees", value=[])),
        ("random_forest", _set("estimator", "divisor", value=0)),
    ],
)
def test_contents_are_checked_even_with_a_correct_digest(contents, tmp_path, family, change):
    content = json.loads(contents[family])
    change(content)
    with pytest.raises(ModelFileError):
        load(json.dumps(content), tmp_path)


@pytest.mark.parametrize("text", ["", "[]", "\x80\x04K\x01.", '{"a": NaN}', "[" * 100_000])
def test_other_files_are_refused(contents, tmp_path, text):
    with pytest.raises(ModelFileError):
        load(text, tmp_path)
    with pytest.raises(ModelFileError, match="NaN|Infinity"):
        load(contents["ridge"].replace('"intercept":', '"intercept":NaN,"x":', 1), tmp_path)


def test_a_model_from_colab_ranks_shares_locally(tmp_path, capsys):
    """The whole way: compact inputs, export, import with a digest, then signals from the Qlib panel."""
    from test_models import random_market

    from qlib_bist.colab.workspace import Workspace
    from qlib_bist.data import export_qlib
    from qlib_bist.models.__main__ import main
    from synthetic_market import build

    paths = RuntimePaths(tmp_path / "var")
    data = build(random_market(), "US")
    save_snapshot(data, paths.snapshots, "r")
    export_qlib(paths.snapshots, "r", paths.qlib_data)
    work = Workspace(str(tmp_path / "colab"))
    save_snapshot(data, work.root, "data")
    panel = work.panel()
    file = tmp_path / "model.json"
    model = work.final_model(next(spec for spec in CANDIDATES if spec.family == "ridge"), panel, 5)
    digest = export_model(model, file, **{**ABOUT, "data": work.digest}, sample=panel.tail(500))

    with pytest.raises(ModelFileError, match="mismatch"):
        main(["import", str(file), "--sha256", "0" * 64], paths=paths)
    with pytest.raises(ValueError, match="not imported"):
        main(["signals", "r", "--horizon", "5", "--model", model.version], paths=paths)
    assert main(["import", str(file), "--sha256", digest], paths=paths) == 0
    assert '"status": "UNVALIDATED"' in capsys.readouterr().out
    with pytest.raises(FileExistsError):
        main(["import", str(file), "--sha256", digest], paths=paths)
    with pytest.raises(ValueError, match="trained for"):
        main(["signals", "r", "--horizon", "20", "--model", model.version], paths=paths)
    assert main(["signals", "r", "--horizon", "5", "--model", model.version], paths=paths) == 0
    output = capsys.readouterr().out
    assert "SYNTHETIC DATA" in output and "Model status: UNVALIDATED" in output and "no out-of-sample test" in output
    (written,) = (paths.research / "r").glob("signals-*.json")
    signals = json.loads(written.read_text())["signals"]
    assert {signal["model_status"] for signal in signals} == {"UNVALIDATED"}
    # Qlib's inputs and the ones computed without it lead to the same ranking.
    last = panel.loc[panel.index.get_level_values("datetime").max()]
    expected = model.predict(last).sort_values(ascending=False)
    np.testing.assert_allclose([s["predicted_return"] for s in signals], expected, atol=1e-5)

    ModelRegistry(paths.models / "registry.jsonl").record(model.version, Status.SUSPENDED, "test")
    with pytest.raises(ValueError, match="SUSPENDED"):
        main(["signals", "r", "--horizon", "5", "--model", model.version], paths=paths)
    stored = paths.models / f"{model.version}.json"
    stored.write_bytes(stored.read_bytes() + b" ")
    with pytest.raises(ModelFileError, match="mismatch"):
        main(["signals", "r", "--horizon", "5", "--model", model.version], paths=paths)
