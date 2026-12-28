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
  models/             features, models, validation, research signals      implemented
  risk/ portfolio/ dashboard/      placeholders
qlib/                 upstream Microsoft Qlib
requirements/         our locked environment
tests/bist/           our offline tests
var/                  local runtime state, ignored by Git
```

The data layer does not import Qlib and is described in [market data layer](../data/schemas.md).

Intended data flow (implemented up to signals; the rest is planned):

```text
Market data -> Validation -> Features -> Models -> Signals -> Risk -> Paper trading -> Reports
```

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
