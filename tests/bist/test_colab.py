"""Uploads to Google Colab, the session state and the notebooks. The notebooks are not run on Colab here."""

import ast
import hashlib
import io
import json
import re
import subprocess
import sys
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from synthetic_market import build, synthetic_rows

from qlib_bist.colab.__main__ import main
from qlib_bist.colab import pipeline
from qlib_bist.colab.archives import CODE, MASTER, pack_code, pack_data, prepare_upload, unpack
from qlib_bist.colab.workspace import SYNTHETIC_NOTICE, Workspace
from qlib_bist.config import RuntimePaths
from qlib_bist.data import DataPermissionError, load_snapshot, save_snapshot
from qlib_bist.data.synthetic import synthetic_market
from qlib_bist.models.regressors import CANDIDATES

ROOT = Path(__file__).resolve().parents[2]
NOTEBOOKS = sorted((ROOT / "notebooks" / "colab").glob("*.ipynb"))
NAMES = [
    "00_environment_setup",
    "01_data_import_validation",
    "02_feature_engineering",
    "03_baseline_model_training",
    "04_advanced_model_research",
    "05_walk_forward_validation",
    "06_model_evaluation",
    "07_secure_model_export",
    "08_turkish_nlp_evaluation",
    "QLIB_AI_BIST_MASTER",
]


def cells(path, kind):
    return [
        "".join(c["source"]) for c in json.loads(path.read_text(encoding="utf-8"))["cells"] if c["cell_type"] == kind
    ]


def test_all_notebooks_exist():
    assert [path.stem for path in NOTEBOOKS] == NAMES
    # The upstream .gitignore excludes notebooks; without the exception they would be missing from commits.
    rules = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert rules.index("!/notebooks/colab/*.ipynb") > rules.index("*.ipynb")
    assert rules.index("!/docs/data/template/*.csv") > rules.index("*.csv")


@pytest.mark.parametrize("path", NOTEBOOKS, ids=lambda path: path.stem)
def test_notebook_structure(path):
    content = json.loads(path.read_text(encoding="utf-8"))
    assert content["nbformat"] == 4 and content["metadata"]["kernelspec"]["name"] == "python3"
    assert len({cell["id"] for cell in content["cells"]}) == len(content["cells"])
    for cell in content["cells"]:
        if cell["cell_type"] == "code":  # no stored results: they could contain data or be mistaken for real ones
            assert cell["outputs"] == [] and cell["execution_count"] is None
    text, code = "\n".join(cells(path, "markdown")), cells(path, "code")
    for part in ("**Girdi**", "**Çıktı**", "**Donanım**", "CPU", ".env", "yatırım tavsiyesi değildir", "Sentetik"):
        assert part in text, part
    text_only = path.stem.startswith("08")  # works with sentences, not with prices
    assert text_only or "calisma.notice(" in "\n".join(code)  # says whether the data is synthetic
    assert code[0] == cells(NOTEBOOKS[0], "code")[0]
    if path.stem not in (NAMES[0], NAMES[-1]) and not text_only:
        assert code[1] == cells(NOTEBOOKS[1], "code")[1]


@pytest.mark.parametrize("path", [*NOTEBOOKS, ROOT / "notebooks/colab/research_models.py"], ids=lambda path: path.stem)
def test_notebook_code_is_safe(path):
    code = cells(path, "code") if path.suffix == ".ipynb" else [path.read_text(encoding="utf-8")]
    forbidden = {"pickle", "joblib", "dill", "requests", "urllib", "socket", "subprocess", "lightgbm", "qlib"}
    for source in code:
        tree = ast.parse(source)  # also refuses "!pip" and "%" lines
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            names += [node.module] if isinstance(node, ast.ImportFrom) else []
            assert not {name.split(".")[0] for name in names} & forbidden
            if isinstance(node, ast.Call):
                called = getattr(node.func, "attr", getattr(node.func, "id", None))
                assert called not in {"eval", "exec", "read_pickle", "load", "save", "mount", "system", "get_ipython"}
    joined = "\n".join(code)
    assert not re.search(r"API_KEY|TOKEN|PASSWORD|userdata", joined, re.IGNORECASE)


def test_published_language_models_are_pinned_and_cannot_run_code():
    source = (ROOT / "notebooks/colab/turkish_models.py").read_text(encoding="utf-8")
    values = {
        keyword.arg: getattr(keyword.value, "value", None)
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        for keyword in node.keywords
    }
    assert values["use_safetensors"] is True and values["token"] is False
    assert '"trust_remote_code": False' in source and "trust_remote_code=True" not in source
    namespace = {"__name__": "turkish_models"}
    exec(compile(source, "turkish_models.py", "exec"), namespace)  # our own file; imports nothing heavy
    candidates = namespace["CANDIDATES"].values()
    assert all(re.fullmatch(r"[0-9a-f]{40}", c.revision) and c.licence in ("MIT", "Apache-2.0") for c in candidates)
    assert not any(re.search(r"\.(bin|pt|pkl|py|h5)$", name) for name in namespace["_FILES"])
    code = "\n".join(cells(ROOT / "notebooks/colab/08_turkish_nlp_evaluation.ipynb", "code"))
    assert "MODELLERI_INDIR = False" in code


def test_the_code_archive_contains_only_listed_modules(tmp_path):
    digest = pack_code(ROOT, tmp_path / "a.zip")
    assert (
        digest == pack_code(ROOT, tmp_path / "b.zip") == hashlib.sha256((tmp_path / "a.zip").read_bytes()).hexdigest()
    )
    with zipfile.ZipFile(tmp_path / "a.zip") as archive:
        assert sorted(archive.namelist()) == sorted(CODE)
        text = b"\n".join(archive.read(name) for name in archive.namelist())
    assert all(name.endswith(".py") for name in CODE)
    assert not {"twelve_data", "sec_splits", "sec_edgar", "configs", "tracking", "runtime"} & {
        Path(n).stem for n in CODE
    }
    environment = ROOT / ".env"
    if environment.exists():
        for line in environment.read_text(encoding="utf-8").splitlines():
            value = line.partition("=")[2].strip().strip("\"'")
            assert len(value) < 8 or value.encode() not in text


def test_the_archive_works_without_qlib_yaml_or_network_clients(tmp_path):
    pack_code(ROOT, tmp_path / "code.zip")
    with zipfile.ZipFile(tmp_path / "code.zip") as archive:
        archive.extractall(tmp_path / "code")
    script = (
        "import sys\n"
        f"sys.path[:0] = [{str(tmp_path / 'code')!r}, {str(tmp_path / 'code/notebooks/colab')!r}]\n"
        "for name in ('qlib', 'ruamel', 'requests', 'mlflow', 'torch', 'xgboost'): sys.modules[name] = None\n"
        "import research_models, qlib_bist\n"
        "from qlib_bist.colab import workspace\n"
        "import qlib_bist.models.evaluation, qlib_bist.models.governance, qlib_bist.models.portable\n"
        "assert 'code' in qlib_bist.__file__\n"
        "research_models.register()\n"
        "import turkish_models\n"
        "from qlib_bist.news.evaluation import compare\n"
        "assert compare()['event']['kurallar']['examples'] == 55\n"
    )
    result = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, cwd=tmp_path)
    assert result.returncode == 0, result.stderr


def real_rows(provider):
    rows = synthetic_rows()
    rows["provenance"] = [{**row, "provider": provider, "is_synthetic": False} for row in rows["provenance"]]
    return rows


def test_real_data_needs_a_permission_for_the_cloud(tmp_path, capsys):
    paths = RuntimePaths(tmp_path)
    save_snapshot(build(real_rows("Twelve Data")), paths.snapshots, "us")
    save_snapshot(build(real_rows("Example")), paths.snapshots, "other")
    save_snapshot(build(synthetic_rows()), paths.snapshots, "syn")
    statement = "Written permission of Example Inc., letter of 2026-12-01"
    with pytest.raises(DataPermissionError, match="must not be uploaded"):
        pack_data(paths.snapshots, "us", tmp_path / "x.zip", permission=statement)
    for permission in (None, "", "yes"):
        with pytest.raises(DataPermissionError, match="who allowed"):
            pack_data(paths.snapshots, "other", tmp_path / "x.zip", permission=permission)
    assert not (tmp_path / "x.zip").exists()
    assert main(["data", "us", "--permission", statement], paths=paths) == 1
    assert main(["data", "other", "--permission", statement], paths=paths) == 0
    with zipfile.ZipFile(paths.colab / "veri-other.zip") as archive:
        assert archive.read("cloud-permission.txt").decode() == statement
    capsys.readouterr()
    assert main(["data", "syn"], paths=paths) == 0
    digest = capsys.readouterr().out.strip().rsplit(" ", 1)[1]

    content = (paths.colab / "veri-syn.zip").read_bytes()
    with pytest.raises(ValueError, match="SHA-256"):
        Workspace(str(tmp_path / "w1")).use_archive(content + b"x", digest)
    work = Workspace(str(tmp_path / "w2"))
    work.use_archive(content, digest)
    assert work.data().daily_prices.equals(load_snapshot(paths.snapshots, "syn").daily_prices)
    with pytest.raises(ValueError, match="zaten veri var"):
        work.use_archive(content, digest)


@pytest.mark.parametrize("name", ["../evil.json", "/evil.json", "C:/evil.json", "evil.pkl", "data/../../evil.json"])
def test_archives_cannot_write_elsewhere(tmp_path, name):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("manifest.json", "{}")
        archive.writestr(name, "x")
    with pytest.raises(ValueError, match="Unexpected"):
        unpack(buffer.getvalue(), tmp_path / "out", r"manifest\.json|[a-z_]+\.parquet")
    assert not (tmp_path / "out").exists()


def test_archives_are_limited_in_size(tmp_path, monkeypatch):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("a.json", b"0" * 100_000)
    monkeypatch.setattr("qlib_bist.colab.archives.MAX_CONTENT_BYTES", 99_999)
    with pytest.raises(ValueError, match="too large"):
        unpack(buffer.getvalue(), tmp_path / "out", r"a\.json")


def test_an_interrupted_session_continues(tmp_path, capsys):
    ridge = next(spec for spec in CANDIDATES if spec.family == "ridge")
    first = Workspace(str(tmp_path / "one"))
    save_snapshot(synthetic_market(shares=8, end=date(2023, 12, 29)), first.root, "data")
    assert first.notice() == SYNTHETIC_NOTICE and "error" not in set(first.quality()["severity"])
    panel = first.panel()
    started = first.predictions(ridge, panel, 5, [2022])
    second = Workspace(str(tmp_path / "two"))
    second.restore(first.pack())
    capsys.readouterr()
    pd.testing.assert_frame_equal(second.panel(), panel)
    both = second.predictions(ridge, second.panel(), 5, [2022, 2023])
    assert "2023: hesaplandı" in (printed := capsys.readouterr().out) and "2022" not in printed
    pd.testing.assert_series_equal(both.loc["2022"], started)
    with pytest.raises(ValueError, match="boş değil"):
        second.restore(first.pack())


def test_one_command_prepares_everything(tmp_path):
    snapshots, folder = tmp_path / "snapshots", tmp_path / "upload"
    save_snapshot(build(real_rows("Twelve Data")), snapshots, "us")
    save_snapshot(build(real_rows("Example")), snapshots, "other")
    statement = "Written permission of Example Inc., letter of 2026-12-01"
    digest = prepare_upload(ROOT, folder)
    assert sorted(path.name for path in folder.iterdir()) == [MASTER, "qlib-bist-kod.zip"]
    assert digest == hashlib.sha256((folder / "qlib-bist-kod.zip").read_bytes()).hexdigest()
    for name, permission in (("us", statement), ("other", None)):
        with pytest.raises(DataPermissionError):
            prepare_upload(ROOT, folder, snapshots=snapshots, data=name, permission=permission)
    prepare_upload(ROOT, folder, snapshots=snapshots, data="other", permission=statement)
    assert sorted(path.name for path in folder.iterdir()) == [MASTER, "qlib-bist-kod.zip"]
    with zipfile.ZipFile(folder / "qlib-bist-kod.zip") as archive:
        assert sorted(archive.namelist()) == sorted([*CODE, "veri.zip"])
        archive.extract("veri.zip", tmp_path)
    work = Workspace(str(tmp_path / "work"))
    work.use_packed(str(tmp_path / "veri.zip"))
    assert not work.data().is_synthetic


def test_master_notebook_covers_every_step():
    text = "\n".join(cells(NOTEBOOKS[-1], "code"))
    for number in range(1, len(pipeline.STEPS) + 1):
        assert f"ilerleme.step({number})" in text
    assert 'VERI = "sentetik"' in text and "Twelve Data" in "\n".join(cells(NOTEBOOKS[-1], "markdown"))


def test_models_are_only_trained_on_enough_data(tmp_path):
    work = Workspace(str(tmp_path))
    save_snapshot(synthetic_market(shares=8, end=date(2023, 12, 29)), work.root, "data")
    small = pipeline.adequacy(work.data(), work.panel(), 20)
    assert not small.basic and not small.advanced
    assert any("Endeks üyeliği" in text for text in pipeline.data_warnings(work))
    chosen, tested = pipeline.plan_years(work.panel(), 20)
    assert (chosen, tested) == ([2022], [2023])  # two years come first, for training only
    enough = synthetic_market(shares=20, end=date(2023, 12, 29))
    from qlib_bist.models.panel import compact_panel

    judged = pipeline.adequacy(enough, compact_panel(enough, (20,)), 20)
    assert judged.basic and not judged.advanced
