# Security findings

Status as of 2026-12-28, for upstream commit `8a165037` plus our changes. This is a review of known risks, not a statement that the software is safe.

## Resolved or removed from the runtime

| Finding | Resolution |
|---|---|
| Vulnerable MLflow range | `mlflow-skinny` 3.19, no server component |
| Vulnerable filelock range | filelock 4.7 |
| Unsafe checkpoint loading in `qlib.rl` | RL packages are not installed; the module cannot be imported |
| Outdated pins in `examples/` | Not installed |
| Release and stale workflows in the fork | Jobs are skipped outside `microsoft/qlib` |
| Workflows without explicit permissions | Read-only token |
| Upstream test workflows download example data without a checksum | Jobs are skipped outside `microsoft/qlib`. `bist.yml` replaces them and uses synthetic data only |
| `git diff`, `git status`, command line and `_QLIB_*` variables copied into experiment records | `LocalRecorder` records only the commit and whether the tree was modified |
| Artifacts loaded with `trusted=True` or a custom unpickler | `LocalRecorder` refuses both, for new and existing runs |
| Configurations naming `.pkl` or `.h5` files, which Qlib opens without restrictions | Rejected by `load_trusted_config` |

## Open

The unsafe code below still exists in `qlib/`. Our guards only help code that uses them.

| Risk | Location | Current control |
|---|---|---|
| `Serializable.load` runs arbitrary code by default | `qlib/utils/serial.py` | Project rule: use `load_verified_pickle` |
| Unrestricted `pd.read_pickle` | `qlib/data/cache.py`, `qlib/utils/__init__.py` | Disk caches are off in `init_qlib` |
| `qrun` renders templates, logs the environment variables they name, and imports any package | `qlib/cli/run.py` | Project rule: use `load_trusted_config` |
| Market data used outside its licence | Any provider or import | `collect` requires confirmed permission; imports require a stated authorisation, which cannot be checked; data stays in `var/` |
| Example data is downloaded without a checksum | `qlib/tests/data.py` | Project rule; blocked in tests by the offline plugin |
| LightGBM CVE-2026-92786, no fixed release | Not installed | Reviewed for Phase 5: still no fix in 4.7.0; scikit-learn is used instead |
| An old token-like string in Git history | `qlib/tests/data.py`, commit `21f0b394` | From public upstream history; not ours, and not tested for validity |

**Upstream tests.** Last run in Phase 6, offline: 572 passed, 8 failed, 30 errors, 31 skipped, 2 files not collectable. `qlib/` has not changed since. Failures and errors come from example data that we do not download and packages that we do not install; they are not fixed.

**Unresolved, summarised:** the upstream loaders in the table above, Pillow CVE-2026-137940 without a fix (blocked, see [dashboard](#dashboard)), the token-like string in the public history, and the points under *What this does not cover*.

## How the boundary is enforced

Application code enters Qlib through `init_qlib()`, which always installs `LocalExpManager`. `tests/bist/test_security_boundary.py` reads the source of `qlib_bist` and fails if it imports pickle-like loaders or network clients, passes `trusted` or `weights_only`, or starts Qlib any other way.

The data command line, `python -m qlib_bist.data`, reads only CSV, Parquet and TOML, with size limits, and never follows links out of the dataset directory. `init_qlib()` refuses Qlib data that `export_qlib()` did not write. Only five files may use the network: `data/twelve_data.py`, `data/sec_splits.py`, `fundamentals/sec_edgar.py`, `news/rss.py` and `notifications/telegram.py`. All use HTTPS to fixed addresses, no redirects and no proxy settings from the environment. The API key is read from `.env` or the environment, sent only in a request header and never stored with the answers.

Trained models are never pickled. `models/portable.py` writes and reads them as JSON with numbers only, requires a SHA-256 from a separate source, and checks every value; tree nodes must point forwards, so a manipulated file cannot cause an endless loop.

## Paper trading

| Risk | Control |
|---|---|
| Virtual orders reach a real account | No broker code exists. A test limits network clients to five named files, none of them in `paper_trading` |
| A model or configuration is changed later | SHA-256 of the frozen configuration and model file, compared in every cycle |
| The database is damaged or taken from an older state | One transaction per session, automatic copies, integrity check before a restore; an active halt survives a restore |
| Keys in the database, log or reports | Never written; a test searches for them |
| The bot changes Windows | It installs nothing. Autostart is described for the user to do by hand |

Anyone who can write to `var/paper` can change results. The bot protects against mistakes, not against its owner.

**Failure tests.** Tests cover a process that is killed in the middle of a cycle, restart, interrupted jobs, a second run at the same time, an unreachable or exhausted price service, stale, missing and wrong prices, a halt across restart and restore, damaged or foreign databases, changed models and snapshots, and mixing of demo and real data. A power failure while Windows writes to the disk was not tested; SQLite is designed for it, and there is a copy for every session.

## News and notifications

| Risk | Control |
|---|---|
| Instructions, markup or control characters in news | Text is only data: cleaned, limited in length, stored through parameters, sent without formatting. Nothing in it is executed or followed |
| Hostile feeds | https and named hosts only, no redirects, 5 MB limit, DOCTYPE and ENTITY refused, short timeouts |
| Collection without permission | Terms checked before every request; KAP, MKK and Borsa İstanbul addresses refused |
| Telegram token in logs, errors or the database | It is part of the address, so errors are rewritten without it, the library's request log is silenced, and settings errors never repeat values. Tests search for it |
| Messages to strangers | Only private chats listed in `.env`. The bot reads no commands |
| Floods and repetition | Unique keys, limits per run and day, expiry |
| A failing source stops the portfolios | News and notifications run after the bot's jobs, and their errors are contained. A request can delay the next check by some seconds |

Telegram and its operators can read the messages. Whoever controls the bot account at BotFather can read and send in its name.

Published language models are data from strangers. None is stored or loaded here; notebook 08 accepts pinned safetensors files only.

## Dashboard

| Risk | Control |
|---|---|
| Access from the network | Bound to `127.0.0.1`, checked in code. No option changes the address; nothing touches the firewall |
| Another website sends requests to the local page | Host names limited to this computer, CORS and XSRF protection on |
| A button acts twice, or a page view acts at all | One-use tickets, one job at a time, the bot's locks. Pages open the database read-only |
| Commands from user input | One fixed command starts the bot. Folders are chosen from a list, file names of uploads are never used |
| Hostile upload | Only JSON models with a matching SHA-256, and CSV or JSONL news. 25 MB limit, no pickle |
| Markup in news, names or reasons | Escaped in `ui.py`; links only to plain https addresses. No remote images |
| Keys on the page | Only whether they exist is shown. Logs and errors pass through `redact` |
| Invented and real data mixed | Separate folders and databases; actions refuse a database with the wrong kind |
| Usage data sent to Streamlit | Switched off. In the browser test, no request left the computer |

There is no login: whoever uses this Windows account can use the dashboard. `redact` recognises the values in `.env` and common patterns, not every possible secret.

**Mitigated finding without a fix:** [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) in Pillow, which Streamlit requires.

| Question | Advisory, read on 2026-12-28 |
|---|---|
| Affected | All versions up to 13.0.0, the newest. No patched version, so changing the version does not help |
| Severity | Moderate, CVSS 4.0 score 5.7. Local, passive user interaction. Only availability: the program crashes |
| Trigger | A crafted 32-bit TIFF, then a division or modulo by -1 in `ImageMath` |
| Exposure here | The dashboard accepts no pictures. In the installed packages, only Pillow itself contains `ImageMath` |
| Mitigation | `qlib_bist/dashboard/__init__.py` makes `PIL.ImageMath` impossible to import. A test checks it |

Update Pillow as soon as a fix exists, and check then whether the block can go.

## Google Colab

| Risk | Control |
|---|---|
| Secrets or private files are uploaded | The code archive is built from a fixed list; a test compares it with the values in `.env`. Notebooks never ask for keys, and a test looks for them |
| Licensed data is uploaded | Refused without a stated permission, and always for Twelve Data. The statement itself cannot be checked |
| Manipulated archive or model | SHA-256, strict file names, size limits, and checks of every value |
| Packages from the internet | Notebooks install nothing. They use what Colab provides, and record the versions |
| Drive access | Not used: mounting would expose all files in the user's Drive |

What remains: Google can see what runs in a session. Comparing the code archive's digest in the notebook is optional. Whoever changes both a model file and the digest shown to the user cannot be detected.

What this does not cover:

- Code that imports `qlib` or `mlflow` directly, including the installed `qrun` command, bypasses all of it.
- `LocalRecorder` recognises credentials by parameter name and by passwords in URLs. A secret stored under a harmless name, or inside a saved object, is not detected.
- MLflow adds the operating system user name and the script path to each run. They stay in `var/`.

`load_trusted_config` narrows what a configuration can do, but it is not a sandbox. Allowed packages contain functions that read files.

## Reporting

The root `SECURITY.md` belongs to upstream and applies to Qlib itself. Do not send issues in `qlib_bist` to Microsoft; report them privately to the owner of this repository.
