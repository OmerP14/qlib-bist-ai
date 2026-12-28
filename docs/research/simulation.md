# Portfolio simulation

`qlib_bist.backtesting.simulate` follows target weights on raw prices. It exists because Qlib's exchange works on adjusted prices and models neither settlement nor price steps. With these rules switched off, both give the same result; `tests/bist/test_simulator.py` checks this.

## Rules

| Topic | Rule |
|---|---|
| Timing | A decision after the close is filled at the **next open** at the earliest |
| Settlement | Sale proceeds and dividends buy nothing until they settle: US T+1, BIST T+2 |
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
- **Old price steps and limits.** Today's BIST steps are applied to the whole history. Limits come from the imported tables.
- **Mergers and demergers**, which are refused.

The Phase 4 rules in [baselines](../strategies/baselines.md) still run on Qlib's exchange. Compare strategies only within one of the two.
