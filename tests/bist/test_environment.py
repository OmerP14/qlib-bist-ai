"""Checks that the locked environment is isolated and stays minimal."""

import importlib
import pkgutil
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest
import yaml
from packaging.requirements import Requirement

import qlib_bist

ROOT = Path(__file__).resolve().parents[2]


def _locked():
    pins = {}
    for name in ("bist.lock", "bist-dev.lock", "dashboard.lock"):
        text = (ROOT / "requirements" / name).read_text(encoding="utf-8")
        for package, version, marker in re.findall(r"^([a-z0-9-]+)==([^\s;]+)(?: ;([^\\\n]*))?", text, re.M):
            if "win32" not in marker or sys.platform == "win32":
                pins[package] = version
    return pins


def _installed():
    return {re.sub(r"[-_.]+", "-", dist.metadata["Name"]).lower(): dist.version for dist in metadata.distributions()}


def test_interpreter_is_an_isolated_python_3_12():
    assert sys.version_info[:2] == (3, 12)
    assert sys.prefix != sys.base_prefix
    assert Path(sys.prefix) == ROOT / ".venv"
    settings = (Path(sys.prefix) / "pyvenv.cfg").read_text(encoding="utf-8")
    assert "include-system-site-packages = false" in settings


def test_installed_packages_match_the_lock():
    installed = _installed()
    installed.pop("pyqlib")
    assert installed == _locked()


@pytest.mark.parametrize(
    "package", ["torch", "tianshou", "gym", "lightgbm", "mlflow", "flask", "matplotlib", "jupyter", "nbconvert"]
)
def test_excluded_packages_are_absent(package):
    assert package not in _installed()


def test_import_has_no_side_effects(tmp_path):
    code = "import sys, qlib_bist, qlib_bist.security; print('qlib' in sys.modules, 'mlflow' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, check=True)
    assert result.stdout.split() == ["False", "False"]
    assert not list(tmp_path.iterdir())


def test_rl_module_cannot_be_imported():
    with pytest.raises(ModuleNotFoundError):
        import qlib.rl.trainer  # noqa: F401


def test_only_reviewed_workflows_run_in_this_repository():
    active = set()
    for path in (ROOT / ".github" / "workflows").glob("*.yml"):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not all(job.get("if") == "github.repository == 'microsoft/qlib'" for job in workflow["jobs"].values()):
            active.add(path.name)
            assert workflow["permissions"] == {"contents": "read"}, path.name
            assert not any("permissions" in job for job in workflow["jobs"].values()), path.name
    assert active == {"bist.yml", "lint_title.yml"}


def test_bist_workflow_pins_actions_and_uses_no_secrets():
    text = (ROOT / ".github" / "workflows" / "bist.yml").read_text(encoding="utf-8")
    actions = re.findall(r"uses: (\S+)", text)
    assert actions and all(re.fullmatch(r"[\w/-]+@[0-9a-f]{40}", action) for action in actions)
    assert "secrets." not in text


# Every way in which the environment differs from upstream's requirements.
# Reasons are in docs/development/dependencies.md; add new ones there as well.
UPSTREAM_DEVIATIONS = {
    "filelock": "installed at a newer version",
    "gym": "not installed",
    "jupyter": "not installed",
    "lightgbm": "not installed",
    "matplotlib": "not installed",
    "mlflow": "not installed",  # mlflow-skinny provides the module
    "nbconvert": "not installed",
}


def test_only_documented_upstream_requirements_are_unmet():
    installed, unmet = _installed(), set()
    for requirement in map(Requirement, metadata.requires("pyqlib")):
        if requirement.marker and not requirement.marker.evaluate({"extra": ""}):
            continue
        name = re.sub(r"[-_.]+", "-", requirement.name).lower()
        if name not in installed or not requirement.specifier.contains(installed[name], prereleases=True):
            unmet.add(name)
    assert unmet == set(UPSTREAM_DEVIATIONS)


def test_every_bist_module_imports_without_the_excluded_packages():
    # Runs in the same environment, where test_excluded_packages_are_absent holds.
    names = [module.name for module in pkgutil.walk_packages(qlib_bist.__path__, "qlib_bist.")]
    assert "qlib_bist.config.tracking" in names
    for name in names:
        importlib.import_module(name)
