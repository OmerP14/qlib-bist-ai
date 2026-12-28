# Roadmap

Each phase needs explicit approval before it starts. Only phases marked **done** are implemented.

| Phase | Scope | Status |
|---|---|---|
| 0 | Security and architecture audit | **Done** |
| 1 | Secure, reproducible foundation | **Done** |
| 2 | Data source research, schemas, quality checks and storage, on synthetic data | **Done**, awaiting review |
| 2b | First real data provider and BIST 100 membership history | Blocked: needs usage rights and approval |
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

**Before any real data is collected (2b)**

- Which route in [providers](../data/providers.md): written permission from Borsa İstanbul, DataStore, or a paid provider?
- May index notices be stored to rebuild BIST 100 membership since July 2013? Until then, back-tests carry survivorship bias and must say so.

**Before Phase 3**

- Phase 3 code can be written and tested on synthetic data. Its results can only be validated against the market after 2b.

**Before Phase 5**

- Is there a fixed LightGBM release, or is loading only our own models an accepted mitigation?

**Before Phase 10**

- What are the access terms of the KAP data service?

**Before anyone else receives signals**

- Does Turkish capital markets regulation require a licence? This needs legal advice.
