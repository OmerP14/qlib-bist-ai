# Qlib BIST AI

A research and paper-trading platform for Borsa Istanbul (BIST), built as an extension of [Microsoft Qlib](https://github.com/microsoft/qlib).

> **Status: early development.** The secure foundation is in place. There is no BIST data, prediction model, trading strategy or dashboard yet, and nothing here produces investment signals.

## What works today

| Area | Implemented |
|---|---|
| Environment | Python 3.12, hash-locked dependencies, no known vulnerabilities in the locked set as of 2026-12-28 |
| Qlib runtime | Local initialisation with SQLite experiment tracking (`qlib_bist.config`) |
| Security guards | Verified pickle loading, configuration allowlist, localhost-only checks (`qlib_bist.security`) |
| Tests | Offline tests on synthetic data, with network access blocked (`tests/bist`) |

The packages `data`, `models`, `strategies`, `backtesting`, `risk`, `portfolio` and `dashboard` are empty placeholders.

## What is planned

- BIST historical data, trading calendar and corporate actions
- BIST market rules: price limits by market, price steps, costs and T+2 settlement
- Baseline and machine learning models with chronological out-of-sample validation
- Risk management and paper trading
- Turkish-language dashboard
- KAP disclosure and news analysis
- Notifications

Planned features may change or be dropped. See the [roadmap](docs/development/roadmap.md).

## Getting started

You need Windows, Python 3.12, [uv](https://docs.astral.sh/uv/) and the Microsoft C++ Build Tools. Follow the [Windows setup guide](docs/development/windows-setup.md), then run the tests from the repository root:

```powershell
.venv\Scripts\python.exe -m pytest tests/bist
```

## Documentation

- [Architecture](docs/architecture/overview.md)
- [Windows setup](docs/development/windows-setup.md)
- [Dependencies](docs/development/dependencies.md)
- [Roadmap](docs/development/roadmap.md)
- [Security findings and rules](docs/security/findings.md)
- [Original Qlib README](docs/upstream/README.md)

## Principles

- Extend Qlib instead of modifying it.
- Avoid look-ahead bias, data leakage and survivorship bias.
- Include commissions, slippage and other transaction costs in every evaluation.
- Compare against an appropriate benchmark and report results that fail to beat it.
- Never commit credentials, brokerage details or personal financial data.

## Disclaimer

This software is for research, education and simulated trading. It is not investment advice. Real-money trading is out of scope. Past or simulated performance does not guarantee future results.

## License

[MIT](LICENSE). Microsoft Qlib is copyright Microsoft Corporation, and its copyright and license notices are preserved. This is an independent project, not affiliated with or endorsed by Microsoft.
