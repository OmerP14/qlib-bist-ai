# Roadmap

Each phase needs explicit approval before it starts. Only phases marked **done** are implemented.

| Phase | Scope | Status |
|---|---|---|
| 0 | Security and architecture audit | **Done** |
| 1 | Secure, reproducible foundation | **Done** |
| 2 | Data source research, schemas, quality checks and storage | **Done** |
| 3 | Multi-market data engine: local import, corporate action adjustment, Qlib conversion, US price adapter | **Done** |
| 3b | First real data: US with the user's own Twelve Data key, BIST after permission | US prices since 2008 **done** for 77 shares, with splits; dividends, historical members and BIST open |
| 4 | Baseline strategies and BIST market rules | **Done**. BIST rules tested on synthetic data only |
| 5 | Machine learning models, realistic simulation, research signals | **Done**, awaiting review. [No skill beyond volatility found](../research/models.md) |
| 6 | Backtesting and benchmark comparison | Planned |
| 7 | Portfolio and risk management | Planned |
| 8 | Paper trading | Planned |
| 9 | Turkish-language dashboard | Planned |
| 10 | KAP disclosure and news analysis | Planned |
| 11 | Notifications | Planned |
| 12 | Extended validation and security review | Planned |

## Decisions needed

**Before real data is used (3b)**

- US: splits and dividends need a separate source.
- US: a source of historical index members and delisted shares. Without it, no result can show skill.
- BIST: which route in [providers](../data/providers.md)?
- May index notices be stored to rebuild BIST 100 membership since July 2013? Until then, back-tests carry survivorship bias and must say so.

**Before results are taken seriously**

- Real commissions of the user's broker. The current ones are assumptions.
- Dividends. Is an own free Alpha Vantage key acceptable, and may its data be stored?

**Before Phase 6**

- Phase 5 already contains the simulation and the comparison with benchmarks. What should Phase 6 add? Suggested: a universe with historical members first.

**Before Phase 10**

- What are the access terms of the KAP data service?

**Before anyone else receives signals**

- Does Turkish capital markets regulation require a licence? This needs legal advice.
