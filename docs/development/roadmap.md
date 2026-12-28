# Roadmap

Each phase needs explicit approval before it starts. Only phases marked **done** are implemented.

| Phase | Scope | Status |
|---|---|---|
| 0 | Security and architecture audit | **Done** |
| 1 | Secure, reproducible foundation | **Done** |
| 2 | BIST historical data: source and usage rights, calendar, instruments, index membership | Planned |
| 3 | Data validation, corporate actions and preprocessing | Planned |
| 4 | Baseline strategies and BIST market rules | Planned |
| 5 | Machine learning models | Planned |
| 6 | Backtesting and benchmark comparison | Planned |
| 7 | Portfolio and risk management | Planned |
| 8 | Paper trading | Planned |
| 9 | Turkish-language dashboard | Planned |
| 10 | KAP disclosure and news analysis | Planned |
| 11 | Notifications | Planned |
| 12 | Extended validation and security review | Planned |

## Decisions needed

**Before Phase 2 collects any data**

- Which source provides prices, and do its terms allow this use? Terms and prices for Borsa Istanbul DataStore are not yet known.
- Is there a source for historical BIST 100 membership? Without one, results carry survivorship bias and must say so.

**Before Phase 5**

- Is there a fixed LightGBM release, or is loading only our own models an accepted mitigation?

**Before Phase 10**

- What are the access terms of the KAP data service?

**Before anyone else receives signals**

- Does Turkish capital markets regulation require a licence? This needs legal advice.
