# Roadmap

Each phase needs explicit approval before it starts. Only phases marked **done** are implemented.

| Phase | Scope | Status |
|---|---|---|
| 0 | Security and architecture audit | **Done** |
| 1 | Secure project foundation | **Done** |
| 2 | Market data architecture | **Done** |
| 3 | Multi-market data engine | **Done**. US prices since 2008 for 77 shares; no BIST prices yet |
| 4 | Market simulation and baseline strategies | **Done**. BIST rules tested on synthetic data only |
| 5 | AI research and validation | **Done**. [No skill beyond volatility found](../research/models.md) |
| 6 | BIST-first architecture, Google Colab, fundamental analysis and risk management | **Done**. Not run on live Colab; no BIST data |
| 7 | [Automated paper trading](../research/paper-trading.md) | **Done**. BIST side tested on synthetic data only |
| 8 | [News analysis, stock reports](../research/news.md), KAP interface and Telegram notifications | **Done**. No KAP connection, no message sent, quality measured on invented sentences |
| 9 | [Professional Turkish dashboard](../architecture/dashboard.md) | **Done**, awaiting review. BIST pages tested on synthetic data only |
| 10 | Prospective evaluation and paper-trading monitoring | Planned |

The numbering was revised with Phase 6. Older commits may use the previous numbers.

## Decisions needed

**Before BIST data can be used**

- Ask Borsa İstanbul for written permission, or buy from DataStore. Letter and steps in Turkish: [application guide](../data/bist-basvuru-rehberi.md).
- Historical BIST 100 members and sectors. Without members, no result can show skill.
- Permission for processing on Google Colab, asked at the same time.

**Before results are taken seriously**

- Real commissions of the user's broker. The current ones are assumptions.
- Dividends for US shares.
- Test years fixed in advance; see [governance](../research/governance.md).

**To use Phase 8 fully**

- Terms of the MKK API Portal for individuals.
- A Telegram bot of the user, if messages are wanted: [guide](../paper-trading/telegram.md).
- Real announcements with labels from another person, to measure the classification.

**Before Phase 10**

- Approval, and a decision on what to observe: without BIST data, only the US portfolios can collect the 126 sessions.

**Before anyone else receives signals**

- Does Turkish capital markets regulation require a licence? This needs legal advice.
