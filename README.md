# Qlib BIST AI

A private research and paper-trading platform that puts Borsa Istanbul (BIST) first, with US markets second, built as an extension of [Microsoft Qlib](https://github.com/microsoft/qlib).

> **Status: early development.** Data engine, portfolio simulation, prediction models, risk engine, Google Colab notebooks, news analysis, a daily paper-trading bot and a local Turkish dashboard are in place and tested together on synthetic data. **There is no BIST price data yet**, because no free source with clear permission was found. On 77 US shares, **the models showed no skill beyond buying volatile shares**; all of them are marked UNVALIDATED. The prospective evaluation over 126 sessions has not started.

## What works today

| Area | Implemented |
|---|---|
| Environment | Python 3.12, hash-locked dependencies, audited on 2026-12-28. One known finding without a fix, in Pillow for the dashboard, is [mitigated](docs/security/findings.md#dashboard) |
| Qlib runtime | Local initialisation with SQLite experiment tracking (`qlib_bist.config`) |
| Security guards | Verified pickle loading, configuration allowlist, localhost-only checks (`qlib_bist.security`) |
| Market data | Import of local CSV and Parquet files, quality checks, Parquet snapshots, point-in-time index membership and conversion to Qlib (`qlib_bist.data`) |
| Markets | BIST, NASDAQ and NYSE definitions: currency, costs and price limits. Official BIST holidays for 2018 to 2027 (`qlib_bist.markets`) |
| US prices | Adapter for Twelve Data's free plan. Needs your own free API key |
| Baseline strategies | Equal weight, momentum and moving average, as a yardstick for later models (`qlib_bist.strategies`) |
| Portfolio simulation | Next-open fills, settlement, price steps, slippage, order size limits and corporate actions (`qlib_bist.backtesting`) |
| Prediction models | Linear, ridge, random forest and gradient boosting with walk-forward validation, and research signals (`qlib_bist.models`) |
| Model governance | Statuses, fixed requirements for validation, and model files without executable content |
| Risk engine | Three profiles, order review with Turkish explanations, drawdown limits and an emergency halt (`qlib_bist.risk`) |
| Fundamentals | Point-in-time company figures and ratios, aware of inflation accounting. Data for US companies only (`qlib_bist.fundamentals`) |
| Paper trading | Six separate virtual portfolios per market, scheduler, Turkish command line, daily to monthly reports. Starts only with the written approval of the user (`qlib_bist.paper_trading`, `bot.cmd`). Offline demo: `.\bot.cmd demo` |
| News and stock reports | Permitted feeds and files, 12 event classes, rule-based Turkish sentiment, explained reports without a combined score. No KAP connection yet (`qlib_bist.news`, `qlib_bist.intelligence`) |
| Dashboard | Ten Turkish pages in the browser, on this computer only, with a start menu and a check of what imported data are good for (`qlib_bist.dashboard`, `panel.cmd`). Offline demo: `.\panel.cmd demo` |
| Notifications | Optional one-way Telegram messages, off by default (`qlib_bist.notifications`) |
| Google Colab | One master and nine single Turkish notebooks for free Colab (`notebooks/colab`). The user ran the master notebook on Google Colab with synthetic data; its model was imported and works here. The other nine were tested outside Colab only |
| Tests | Offline tests on synthetic data, with network access blocked (`tests/bist`) |

The package `portfolio` is an empty placeholder.

## What is planned

- A permitted source of BIST prices; see the [report in Turkish](docs/data/bist-veri-kaynaklari.md)
- KAP disclosures, once the terms are known
- The prospective evaluation itself, once there are permitted data and the user starts it

Planned features may change or be dropped. See the [roadmap](docs/development/roadmap.md).

## Getting started

You need Windows, Python 3.12, [uv](https://docs.astral.sh/uv/) and the Microsoft C++ Build Tools. Follow the [Windows setup guide](docs/development/windows-setup.md), then run the tests from the repository root:

```powershell
.venv\Scripts\python.exe -m pytest tests/bist
```

Then start the application with `.\panel.cmd`.

## Documentation

- **[Getting started, in Turkish](docs/baslangic.md)**: opening the app, demo, data, Colab, paper trading, stopping
- [Architecture](docs/architecture/overview.md)
- [BIST data sources and next steps, in Turkish](docs/data/bist-veri-kaynaklari.md)
- [Dashboard guide, in Turkish](docs/panel/kullanim.md) and [its design](docs/architecture/dashboard.md)
- [Paper-trading bot, in Turkish](docs/paper-trading/kullanim.md) and [its design](docs/research/paper-trading.md)
- [News and stock reports](docs/research/news.md), guides in Turkish for [news](docs/paper-trading/haberler.md) and [Telegram](docs/paper-trading/telegram.md)
- [Applying for BIST data, in Turkish](docs/data/bist-basvuru-rehberi.md)
- [Google Colab guide, in Turkish](docs/colab/kurulum.md)
- [Importing data](docs/data/import.md)
- [Market data layer](docs/data/schemas.md)
- [Baseline strategies](docs/strategies/baselines.md)
- [Portfolio simulation](docs/research/simulation.md)
- [Prediction models and results](docs/research/models.md) and [provider comparison](docs/data/providers.md)
- [Model governance](docs/research/governance.md), [risk engine](docs/research/risk.md) and [fundamentals](docs/data/fundamentals.md)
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
