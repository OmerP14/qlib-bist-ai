# Dependencies

| File | Purpose |
|---|---|
| `requirements/bist.in` | Direct runtime dependencies |
| `requirements/bist-dev.in` | Test and build tools |
| `requirements/dashboard.in` | Streamlit and Plotly, for the dashboard only. Pinned to the versions in `bist.lock` |
| `requirements/colab.in` | Versions that Google Colab provides, for testing the notebooks in a separate environment |
| `requirements/*.lock` | Exact versions and SHA-256 hashes. Generated; do not edit |

`pyproject.toml` still describes upstream Qlib and is not used to resolve our environment.

## Deviations from upstream

`uv pip check` compares the environment with upstream's metadata and reports seven differences. All are intended. `tests/bist/test_environment.py` fails if one appears or disappears.

| Package | Upstream | Here | Used by the BIST runtime? | Reason |
|---|---|---|---|---|
| mlflow | `<3.13` | `mlflow-skinny` 3.19 | Yes, the same `mlflow` module | The allowed range has published advisories, one critical. The skinny package also leaves out the Flask server and UI |
| filelock | `>=3.16,<3.30` | 4.7 | Imported, but Qlib only takes the lock for `file:` tracking, which `LocalExpManager` rejects | The allowed range has 36 published CVEs. Upstream's cap avoids a problem with Linux `fork` and RL data queues |
| lightgbm | Required | Not installed | No | CVE-2026-92786 had no fixed release on 2026-12-28. Phase 5 uses scikit-learn instead |
| gym | Required | Not installed | No, since the change to `qlib/strategy/base.py` | Unmaintained, and RL is out of scope |
| matplotlib | Required | Not installed | No, only `qlib.contrib.report` and one PyTorch model | Plotting is not needed yet |
| jupyter | Required | Not installed | No, never imported by `qlib/` | Large attack surface |
| nbconvert | Required | Not installed | No, never imported by `qlib/` | Same |

An eighth difference, `pyarrow`, was real: Qlib's `StaticDataLoader` needs it to read Parquet. It is now installed, below version 26: newer releases fail to import with NumPy 1.x, and neither `uv` nor `pip check` detects this because the package does not declare it.

Optional upstream packages that are also absent: torch, tianshou, xgboost, catboost, arctic and python-socketio. Without them, 124 modules of `qlib` import normally and 48 do not. The 48 cover RL, PyTorch, LightGBM, XGBoost and CatBoost models, plots, the client/server mode, and two modules that are broken upstream (`qlib.contrib.online.online_model` and `operator`). None is imported by `qlib_bist`. Plotly is installed for our dashboard, but Qlib's plots still fail, because they need matplotlib and an older Plotly.

If this environment is used on Linux, recheck the `filelock` decision first.

## Updating

Set `--exclude-newer` to about a week ago, so that a compromised release has time to be discovered.

```powershell
$opts = "--universal","--python-version","3.12","--generate-hashes","--exclude-newer","2026-12-21","--default-index","https://pypi.org/simple","--no-header"
uv pip compile @opts requirements/bist.in -o requirements/bist.lock
uv pip compile @opts requirements/bist-dev.in -o requirements/bist-dev.lock
uv pip compile @opts requirements/dashboard.in -o requirements/dashboard.lock
```

Add `--upgrade` to move existing pins. Audit **before** installing:

```powershell
uvx --python 3.12 pip-audit --disable-pip --require-hashes -r requirements/bist.lock
uvx --python 3.12 pip-audit --disable-pip --require-hashes -r requirements/bist-dev.lock
uvx --python 3.12 pip-audit --disable-pip --require-hashes -r requirements/dashboard.lock
```

The last command reports CVE-2026-137940 in Pillow, which has no fix and is [blocked in the dashboard](../security/findings.md#dashboard). Anything else is new.

Do not install a lock with an unresolved critical finding. Record any accepted finding in [security findings](../security/findings.md).

## Testing the Colab notebooks

The notebooks install nothing on Colab. To run them here with Colab's versions, create an environment **outside** `.venv`. It is about 600 MB and can be deleted afterwards.

```powershell
uvx --python 3.12 pip-audit --disable-pip --require-hashes -r requirements/colab.lock
uv venv --python 3.13 var\colab-check
uv pip install --python var\colab-check\Scripts\python.exe --require-hashes -r requirements/colab.lock
.venv\Scripts\python.exe -m qlib_bist.colab code
var\colab-check\Scripts\python.exe notebooks/colab/check_notebooks.py var\colab\qlib-bist-kod.zip
```

- On 2026-12-28 the audit found no known vulnerabilities, and all ten notebooks ran, with the optional language models switched off. This was **not** a run on Google Colab.
- When Colab changes its versions, update `colab.in` from [its published list](https://github.com/googlecolab/backend-info) and compile it with `--universal --python-version 3.13`.
- PyTorch is not in the list. It needs the user's approval, so the sequence models are untested.

## Running upstream tests

Many upstream tests download example data. Load the offline plugin so that they fail instead:

```powershell
$env:PYTHONPATH = "$PWD\tests\bist"; $env:MLFLOW_ALLOW_FILE_STORE = "true"
cd tests
..\.venv\Scripts\python.exe -m pytest -p offline_plugin security misc/test_utils.py
```

Some tests do not pass here. Checked individually on 2026-12-28; none is a regression from our changes:

| Tests | Count | Cause |
|---|---|---|
| `security/test_artifact_trust_api.py`: 7 failures, 4 errors | 11 | `torch` is not installed; all of them import DDG-DA |
| `ops/` (5) and `data_mid_layer_tests/` (7): errors | 12 | They download example data from GitHub, which the plugin blocks |
| `data_mid_layer_tests/test_dataloader.py`: 1 failure | 1 | Needs the same example data in `~/.qlib` |

They are left failing rather than skipped or edited.
