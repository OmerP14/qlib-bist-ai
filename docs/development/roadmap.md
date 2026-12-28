# Roadmap

Each phase needs explicit approval before it starts. Only phases marked **done** are implemented.

| Phase | Scope | Status |
|---|---|---|
| 0 | Security and architecture audit | **Done** |
| 1 | Secure, reproducible foundation | **Done** |
| 2 | Data source research, schemas, quality checks and storage | **Done** |
| 3 | Multi-market data engine: local import, corporate action adjustment, Qlib conversion, US price adapter | **Done** |
| 3b | First real data: US with the user's own Twelve Data key, BIST after permission | US prices **done** for ten shares; dividends and BIST open |
| 4 | Baseline strategies and BIST market rules | **Done**, awaiting review. BIST rules tested on synthetic data only |
| 5 | Machine learning models | Planned |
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
- US: which ten shares form the test universe? The current list is provisional.
- BIST: which route in [providers](../data/providers.md)?
- May index notices be stored to rebuild BIST 100 membership since July 2013? Until then, back-tests carry survivorship bias and must say so.

**Before results are taken seriously**

- Which broker's commission should be assumed for BIST and for US shares? Until then, costs are only scenarios.

**Before Phase 5**

- Is there a fixed LightGBM release, or is loading only our own models an accepted mitigation?

**Before Phase 10**

- What are the access terms of the KAP data service?

**Before anyone else receives signals**

- Does Turkish capital markets regulation require a licence? This needs legal advice.
