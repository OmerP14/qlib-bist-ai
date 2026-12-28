# Portfolio simulation

`qlib_bist.backtesting.simulate` follows target weights on raw prices. It exists because Qlib's exchange works on adjusted prices and models neither settlement nor price steps. With these rules switched off, both give the same result; `tests/bist/test_simulator.py` checks this.

## Rules

| Topic | Rule |
|---|---|
| Timing | A decision after the close is filled at the **next open** at the earliest |
| Settlement | Sale proceeds and dividends buy nothing until they settle, after the period that applied on the day of the trade; see below |
| Price steps | Fills are rounded against the investor. BIST: official table for shares. US: one cent, or 0.0001 below one dollar |
| Slippage | A fraction of the opening price, always against the investor |
| Order size | At most 1% of the average volume of the previous 20 sessions per day. The rest follows on later days |
| Price limits | BIST only. No purchase if the share opens at the upper limit, no sale at the lower one |
| Splits, bonus issues | Change the number of shares. Fractions are paid out |
| Dividends | Cash on the ex-date, gross, before settlement |
| Rights issues | Assumed to be sold at their theoretical value |
| Halts | No trade; orders wait |
| Delisting | Paid out at the last price, with a note. This is too friendly in a bankruptcy |
| Position limit | 10% when a decision is made. Prices may carry a position above it afterwards |
| Shares | Whole shares by default; fractions optional |
| Short sales, borrowing | Refused |

## Rules that changed over time

| Rule | History used |
|---|---|
| US settlement | T+3 before 2017-09-05, T+2 before 2024-05-28, then T+1. Sources: [FINRA notice 17-19](https://www.finra.org/rules-guidance/notices/17-19), [SEC press release 2024-62](https://www.sec.gov/news/press-release/2024-62) |
| BIST settlement | T+2 throughout. A move to T+1 is being prepared; press reports expect October 2027, but no official date was found on 2026-12-28. When there is one, add it to `earlier_settlement` in `markets.py` and raise `RULES_VERSION` |
| BIST price limits | From the imported table, by date and segment |
| BIST price steps | **Only today's table**, for every year. Fills in old years are therefore approximate |
| Corporate actions | Take effect on their ex-date. An action announced after its ex-date is refused as an error |

The US history was added in Phase 10. The stored evaluation of `us-77` was made before that, with T+1 for every year, and was **not** repeated: its period has been seen already.

## Default assumptions

| | US | BIST |
|---|---|---|
| Capital | 10,000 USD | 100,000 TRY |
| Commission per side | 0.10% | 0.205% |
| Slippage per side | 0.05% | 0.05% |

These are assumptions stated by the user, **not verified broker tariffs**. Change them with `Assumptions`.

## Not simulated

- **Our own effect on prices** beyond the fixed slippage.
- **The opening auction.** The published opening price is assumed to be available.
- **Taxes, currency conversion and interest on cash.**
- **US regulatory fees on sales**, about 0.002% in 2026. The commission is assumed to include them.
- **Payment dates of dividends.** They are later than the ex-date in reality.
- **BIST steps for ETFs**, which differ from those for shares, and intraday trading halts.
- **Mergers and demergers**, which are refused.

The Phase 4 rules in [baselines](../strategies/baselines.md) still run on Qlib's exchange. Compare strategies only within one of the two.
