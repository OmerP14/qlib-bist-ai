# Company fundamentals

`qlib_bist/fundamentals/` stores reported figures and computes ratios from what was public at a given moment.

| Source | Status |
|---|---|
| KAP, for Turkish companies | **No data.** Interface only; terms of the MKK API Portal are not verified. See [BIST sources](bist-veri-kaynaklari.md) |
| Own CSV or Parquet file | Implemented, `read_facts` |
| SEC EDGAR, for US companies (secondary) | Implemented, `sec_edgar.py`. Tried on AAPL and KO on 2026-12-28 |

Everything about Turkish statements has been tested with invented figures only. Fundamentals are not model inputs yet.

## Figures

One row per figure and filing; see `FACTS_SCHEMA`. A new source implements `FundamentalsProvider`, and `collect_facts` refuses it unless its terms allow automated access and storage.

- **`published_at` decides what is known**, not the closing date. `as_known(facts, moment)` returns the latest version published by then.
- **Corrections are new rows.** The original stays, so a past decision can be repeated with what was known.
- The SEC gives the day of a filing but not the time. It counts from the end of that day in New York.

## Inflation accounting (TMS 29)

Turkish companies state all figures of a report, including last year's, in the purchasing power of its closing date. `purchasing_power_date` records it, and figures with different dates are never combined:

- Growth uses last year's figure **from the same report**. Compared with last year's own report, it would mostly show inflation.
- Twelve-month figures in the middle of a year are usually empty, because the parts have different purchasing power.
- Ratios to the share price use the price of the day and earnings in the purchasing power of the closing date. With high inflation, that makes P/E look too high.

## Metrics

`compute_metrics` returns a value or the reason why there is none:

- Size: revenue, net income, EPS, operating and free cash flow, assets, liabilities, equity, debt, market capitalisation, enterprise value
- Growth: revenue, earnings
- Profitability: gross, operating and net margin, ROE, ROA (on closing balances)
- Valuation and debt: P/E, P/B, debt to equity, EV to sales, EV to EBITDA

Nothing is estimated. Ratios with a negative or zero denominator stay empty, and so does everything that would need a currency conversion.

## Known gaps

- Debt is not taken from the SEC, because companies report its parts under many names. Debt ratios and enterprise value are therefore empty for US companies.
- Some companies report shares outstanding or total liabilities under other names; those figures stay empty.
- If there was a split or bonus issue after the closing date, pass `share_ratio`. The function cannot detect it.
- Banks and insurers use other statements. Revenue and margins are not meaningful for them.
