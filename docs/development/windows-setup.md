# Windows setup

No administrator rights are needed if the prerequisites are already installed. Run everything in PowerShell from the repository root.

## Prerequisites

- Git
- Python 3.12 (Qlib does not support 3.13 or later)
- [uv](https://docs.astral.sh/uv/)
- Microsoft C++ Build Tools with a Windows SDK, to compile two Cython extensions

## Install

```powershell
$env:UV_PYTHON_DOWNLOADS = "never"
uv venv --python 3.12 .venv
uv pip sync --require-hashes --only-binary :all: requirements/bist.lock requirements/bist-dev.lock requirements/dashboard.lock

$env:SETUPTOOLS_SCM_PRETEND_VERSION_FOR_PYQLIB = "0.9.9.dev1"
uv pip install --no-deps --no-build-isolation -e .
```

- The second command installs only files whose hashes are in the lock, and never runs a package's build script.
- `--no-deps` is essential. Without it, pip also installs upstream's dependency set, which includes vulnerable versions.
- The version variable is needed because this fork has no release tags.
- `uv pip sync` removes everything that is not in the lock, including Qlib. Repeat the last command after each sync.

## Verify

```powershell
.venv\Scripts\python.exe -m pytest tests/bist
```

One test checks that the installed packages match the lock exactly.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `Microsoft Visual C++ 14.0 or greater is required` | The C++ Build Tools are missing |
| `No module named 'gym'`, `'torch'` or `'lightgbm'` | The feature is deliberately not installed; see [dependencies](dependencies.md) |
| `ModuleNotFoundError. ... are skipped` messages | Expected: optional Qlib models are not installed |
| `python` starts 3.14 | Use `.venv\Scripts\python.exe` |
| MLflow prints a hint for AI agents | Printed by the MLflow package itself; it can be ignored |

`uv pip check` reports missing `pyqlib` dependencies. This is expected, because the environment does not follow upstream's list.
