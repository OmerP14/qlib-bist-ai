# Architecture

## Layers

```text
qlib_bist/            our extension
  config/             Qlib initialisation and local experiment tracking   implemented
  security/           guards for files, configurations and hosts          implemented
  markets.py          currency, calendar and rules of each market         implemented
  data/               import, checks, storage, Qlib conversion            implemented
  strategies/         baseline rules                                     implemented
  backtesting/        portfolio simulation and performance figures       implemented
  models/             features, models, validation, governance, signals   implemented
  fundamentals/       point-in-time company figures and ratios           implemented, no BIST data
  risk/               order review, profiles, emergency halt             implemented
  colab/              archives for Google Colab and session state        implemented
  paper_trading/      daily virtual portfolios, scheduler, reports, CLI   implemented, no BIST data
  news/               news sources, classification, storage              implemented, no KAP connection
  intelligence/       stock reports, Turkish commands for them           implemented
  notifications/      optional one-way Telegram messages                 implemented, off by default
  dashboard/          local Turkish pages in the browser                 implemented
  portfolio/          placeholder
bot.cmd               starts the Turkish command line on Windows
panel.cmd             start menu and dashboard on Windows
notebooks/colab/      Colab notebooks in Turkish, Colab-only models
qlib/                 upstream Microsoft Qlib
requirements/         our locked environment
tests/bist/           our offline tests
var/                  local runtime state, ignored by Git
```

The data layer does not import Qlib and is described in [market data layer](../data/schemas.md).

Intended data flow (see the table above):

```text
Market data -> Validation -> Features -> Models -> Signals -> Risk -> Paper trading -> Reports
```

`paper_trading` connects these steps; see [paper trading](../research/paper-trading.md). It is the only package that turns signals into orders, and all of them are virtual.

`news`, `intelligence` and `notifications` read the bot's database and add their own tables. Trading code must not import them; only the entry points `__main__.py` and `demo.py` connect both sides. See [news and stock reports](../research/news.md).

`dashboard` sits on top of everything and nothing depends on it; see [dashboard](dashboard.md).

## BIST first

`config/defaults.py` holds the defaults: market BIST, universe BIST 100, 100,000 TRY, Turkish, balanced risk profile. US markets are secondary, with 10,000 USD. Differences between markets stay in `markets.py`, so the same code serves both. Texts that the application shows are Turkish; code, technical documents and command-line help are English.

## Local computer and Google Colab

| Local | Google Colab, free plan |
|---|---|
| Data import and checks, inference, ranking, signals, risk, paper trading, dashboard and notifications | Feature calculation, training, walk-forward validation, evaluation, export |
| Holds keys and licensed data | Gets listed source files, and data only with permission for the cloud |

- `colab/archives.py` packs 39 named files, never the repository. Data needs a permission. `bot.cmd colab-paketi` puts the archive and the master notebook into one folder.
- `colab/pipeline.py` holds the steps that the master notebook and notebooks 06 and 07 share.
- `colab/workspace.py` stores each step, so that an interrupted session continues.
- Models return as JSON; see [model files](../research/models.md#model-files).
- The code in the archive runs without Qlib, YAML or network clients. A test enforces this.
- Colab's library versions differ from ours: `requirements/colab.lock` recreates them for tests, in a separate environment.

## Runtime

`init_qlib(provider_uri)` starts Qlib with these choices:

| Choice | Reason |
|---|---|
| Only data written by `export_qlib`, with matching digests | Keeps unchecked data out. Qlib's default points at an example dataset |
| Region `us` | Avoids the Chinese lot size and price limit. It is a neutral placeholder for every market; rules come from `markets.py` |
| Expression and dataset caches off | No Redis, and no unrestricted pickle cache on disk |
| SQLite tracking through `LocalExpManager` | MLflow has deprecated the file store; artifact location stays explicit |
| `LocalRecorder` for every run | No source changes, arguments or environment in records; no unrestricted unpickling |

## Changes to upstream files

Keep this list complete. It is what can conflict when merging upstream.

| File | Change |
|---|---|
| `qlib/strategy/base.py` | The RL interpreter import moved into `RLIntStrategy`, so ordinary strategies no longer need the unmaintained `gym` package |
| `pyproject.toml` | `qlib_bist` added to `packages` |
| `.gitignore` | Project entries appended |
| `.github/workflows/release.yml`, `stale.yml`, `test_*.yml` | Jobs run only in `microsoft/qlib` |
| `.github/workflows/lint_title.yml`, `test_*.yml` | `permissions: contents: read` |
| `README.md` | Moved to `docs/upstream/README.md`, with relative links adjusted |

## Known limits for later phases

- Qlib does not model settlement, price steps or BIST market segments. `qlib_bist.backtesting` does; see [simulation](../research/simulation.md), which also lists what is still missing.
- BIST price limits differ by market: 20% in Yıldız, 15% in Ana, 10% in Alt, YİP and PÖİP ([procedure, revision of 2026-12-18](https://borsaistanbul.com/files/pay-piyasasi-proseduru.pdf), section 5.1.11).
- Qlib annualises daily results with 238 days and sums returns by default. Pass `N` and `mode` explicitly.
