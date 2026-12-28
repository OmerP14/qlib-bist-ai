"""Checks that the application cannot step around its own security layer."""

import ast
from pathlib import Path

import pytest

import qlib_bist

PACKAGE = Path(qlib_bist.__file__).parent
# module -> files that may import it
RESTRICTED_IMPORTS = {
    "pickle": set(),
    "dill": set(),
    "joblib": set(),
    "marshal": set(),
    "shelve": set(),
    "torch": set(),
    "yaml": set(),
    "ruamel": {"security/configs.py"},
    "subprocess": {"config/tracking.py", "dashboard/process.py"},
    # Only reviewed providers may use the network.
    "socket": set(),
    "urllib": set(),
    "http": set(),
    "requests": {
        "data/twelve_data.py",
        "data/sec_splits.py",
        "fundamentals/sec_edgar.py",
        "news/rss.py",
        "notifications/telegram.py",
    },
}
RESTRICTED_CALLS = {"eval", "exec", "read_pickle", "read_hdf", "system", "popen"}


def _violations(path: Path):
    name = path.relative_to(PACKAGE).as_posix()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        modules = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level:
            modules = [node.module]
        for module in modules:
            if name not in RESTRICTED_IMPORTS.get(module.split(".")[0], {name}):
                yield f"{name}:{node.lineno} imports {module}"
        if isinstance(node, ast.Call):
            called = getattr(node.func, "attr", getattr(node.func, "id", None))
            if called in RESTRICTED_CALLS:
                yield f"{name}:{node.lineno} calls {called}"
            if called == "init" and name != "config/runtime.py":
                yield f"{name}:{node.lineno} starts Qlib outside init_qlib"
            for keyword in node.keywords:
                if keyword.arg in ("trusted", "weights_only", "shell"):
                    yield f"{name}:{node.lineno} passes {keyword.arg}"


def test_news_cannot_reach_decisions_or_orders():
    """The engine does not know that news, reports and notifications exist."""
    optional = ("news", "intelligence", "notifications")
    entry_points = {"__main__.py", "demo.py"}
    folders = [PACKAGE / name for name in ("paper_trading", "risk", "models", "strategies", "backtesting")]
    found = []
    for path in (path for folder in folders for path in folder.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and path.name not in entry_points:
                found += [path.name for name in optional if name in (node.module or "").split(".")]
    assert found == []


def test_application_code_does_not_bypass_the_security_layer():
    files = list(PACKAGE.rglob("*.py"))
    assert len(files) > 10
    assert [violation for path in files for violation in _violations(path)] == []


@pytest.mark.parametrize(
    "code",
    ["import pickle", "from torch import load", "pd.read_pickle(x)", "r.load_object('m', trusted=True)", "qlib.init()"],
)
def test_the_check_above_detects_violations(tmp_path, monkeypatch, code):
    monkeypatch.setattr(f"{__name__}.PACKAGE", tmp_path)
    (tmp_path / "bad.py").write_text(code)
    assert list(_violations(tmp_path / "bad.py"))
