"""Loading of workflow configurations.

A Qlib YAML file can select which Python code runs, so it is treated as code.
This loader does not render templates and only accepts components from an
allowlist of packages. It narrows what a mistaken or tampered file can do, but it
is not a sandbox: only load files you have reviewed. Use it instead of ``qrun``,
which does neither.
"""

from typing import Any, Dict

from ruamel.yaml import YAML

from .paths import PathLike, resolve_inside

ALLOWED_PACKAGES = ("qlib", "qlib_bist")
# Modules in allowed packages that load untrusted checkpoints, build shell
# commands, download data or start unchecked workflows.
BLOCKED_MODULES = ("qlib.rl", "qlib.contrib.tuner", "qlib.contrib.rolling", "qlib.tests", "qlib.cli")
# Qlib opens some configured paths with pandas.read_pickle or read_hdf, which
# can run code. Use load_verified_pickle in code instead.
BLOCKED_FILE_SUFFIXES = (".pkl", ".pickle", ".dill", ".joblib", ".pt", ".pth", ".ckpt", ".h5", ".hdf", ".hdf5")
# "sys" extends sys.path; BASE_CONFIG_PATH pulls in a second, unchecked file.
BLOCKED_TOP_LEVEL_KEYS = ("sys", "BASE_CONFIG_PATH")


class UnsafeConfigError(ValueError):
    """A configuration asks for something outside the allowed policy."""


def _within(module: str, package: str) -> bool:
    return module == package or module.startswith(package + ".")


def _check_module(module: Any, where: str) -> None:
    if not isinstance(module, str) or not all(part.isidentifier() for part in module.split(".")):
        raise UnsafeConfigError(f"{where}: {module!r} is not a plain dotted module path")
    if not any(_within(module, package) for package in ALLOWED_PACKAGES):
        raise UnsafeConfigError(f"{where}: module {module!r} is not in {ALLOWED_PACKAGES}")
    if any(_within(module, blocked) for blocked in BLOCKED_MODULES):
        raise UnsafeConfigError(f"{where}: module {module!r} is excluded from this runtime")


def _check(node: Any, where: str) -> None:
    if isinstance(node, dict):
        if "trusted" in node:
            raise UnsafeConfigError(f"{where}: 'trusted' cannot be set from a configuration file")
        if "module_path" in node:
            _check_module(node["module_path"], f"{where}.module_path")
        for key in ("class", "func"):
            name = node.get(key)
            if isinstance(name, str) and "." in name:
                _check_module(name.rpartition(".")[0], f"{where}.{key}")
        for key, value in node.items():
            _check(value, f"{where}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            _check(value, f"{where}[{index}]")
    elif isinstance(node, str):
        text = node.strip().lower()
        if text.startswith("file:"):
            # Qlib unpickles component values of the form file://...
            raise UnsafeConfigError(f"{where}: file: URIs are not allowed")
        if text.endswith(BLOCKED_FILE_SUFFIXES):
            raise UnsafeConfigError(f"{where}: serialized files cannot be loaded from a configuration")


def load_trusted_config(path: PathLike, *, root: PathLike) -> Dict[str, Any]:
    """Load a YAML mapping from inside ``root`` and enforce the policy above."""
    config = YAML(typ="safe", pure=True).load(resolve_inside(path, root).read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise UnsafeConfigError("The configuration must be a mapping")
    for key in BLOCKED_TOP_LEVEL_KEYS:
        if key in config:
            raise UnsafeConfigError(f"Top-level key {key!r} is not allowed")
    _check(config, "config")
    return config
