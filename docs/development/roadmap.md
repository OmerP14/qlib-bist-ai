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
| 6 | BIST-first architecture, Google Colab, fundamental analysis and risk management | **Done**, awaiting review. Not run on live Colab; no BIST data |
| 7 | Automated paper-trading bot | Planned |
| 8 | News analysis, KAP integration and Telegram notifications | Planned |
| 9 | Professional Turkish dashboard | Planned |
| 10 | Prospective evaluation and paper-trading monitoring | Planned |

The numbering was revised with Phase 6. Older commits may use the previous numbers.

## Decisions needed

**Before BIST data can be used**

- Ask Borsa İstanbul for written permission, or buy from DataStore. Steps and a sample letter in Turkish: [BIST sources](../data/bist-veri-kaynaklari.md).
- Historical BIST 100 members and sectors. Without members, no result can show skill.
- Permission for processing on Google Colab, asked at the same time.

**Before results are taken seriously**

- Real commissions of the user's broker. The current ones are assumptions.
- Dividends for US shares.
- Test years fixed in advance; see [governance](../research/governance.md).

**Before Phase 7**

- Which data does the bot run on? Without BIST data, the choices are synthetic data, or US shares with the user's own key.
- Is once a day after the close enough? The data does not allow more.
- Unvalidated models may run in isolated paper portfolios only. Is a simple rule wanted next to them, as a comparison?

**Before Phase 8**

- Terms of the MKK API Portal for individuals, and a Telegram bot token.

**Before anyone else receives signals**

- Does Turkish capital markets regulation require a licence? This needs legal advice.
