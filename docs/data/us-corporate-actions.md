# US corporate actions

Twelve Data's free plan has neither splits nor dividends. Its answers for AAPL, a trial symbol, are not used for the other shares.

## Splits

A split is accepted only if two independent sources agree:

1. **The ratio**, from the company's own filing at the SEC. The [XBRL interface](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) is free, needs no key and allows 10 requests a second.
2. **The date**, from the raw price: an overnight change of that size, near the date in the filing.

`qlib_bist/data/sec_splits.py` does this. Changes without a matching filing are listed for review and never adjusted automatically. For the eight splits without XBRL data, the ratio was looked up in the company's 8-K.

- `announced_at` is the filing date for those eight. For the others it is the ex-date, the latest possible moment. No model uses it.
- `GOOGL 2014` was the distribution of class C shares. It is treated as 2 for 1, although the two classes traded at slightly different prices.

Splits in the `us-77` data set:

| Share | Ex-date | Ratio | SEC accession number |
|---|---|---|---|
| AAPL | 2014-06-09 | 7 for 1 | 0001193125-14-277160 |
| AAPL | 2020-08-31 | 4 for 1 | 0000320193-20-000096 |
| AMZN | 2022-06-06 | 20 for 1 | 0001018724-22-000019 |
| AVGO | 2024-07-15 | 10 for 1 | 0001730168-24-000099 |
| BKNG | 2026-04-06 | 25 for 1 | 0001075531-26-000008 |
| CL | 2013-05-16 | 2 for 1 | 0001445305-13-001692 |
| CRM | 2013-04-18 | 4 for 1 | 0001193125-14-084762 |
| DUK | 2012-07-03 | 1 for 3 | 0001326160-14-000003 |
| EOG | 2014-04-01 | 2 for 1 | 0000821189-14-000008 |
| FCX | 2011-02-02 | 2 for 1 | 0000831259-10-000078 |
| GILD | 2013-01-28 | 2 for 1 | 0000882095-12-000034 |
| GOOGL | 2014-04-03 | 2 for 1 | 0001652044-16-000012 |
| GOOGL | 2022-07-18 | 20 for 1 | 0001652044-22-000090 |
| ISRG | 2017-10-06 | 3 for 1 | 0001035267-18-000013 |
| ISRG | 2021-10-05 | 3 for 1 | 0001035267-23-000019 |
| KO | 2012-08-13 | 2 for 1 | 0001104659-12-048265 |
| MA | 2014-01-22 | 10 for 1 | 0001193125-13-468488 |
| NEE | 2020-10-27 | 4 for 1 | 0000753308-21-000014 |
| NFLX | 2015-07-15 | 7 for 1 | 0001065280-15-000038 |
| NFLX | 2025-11-17 | 10 for 1 | 0001065280-26-000034 |
| NKE | 2012-12-26 | 2 for 1 | 0000320187-14-000097 |
| NKE | 2015-12-24 | 2 for 1 | 0000320187-16-000242 |
| NVDA | 2021-07-20 | 4 for 1 | 0001045810-22-000036 |
| NVDA | 2024-06-10 | 10 for 1 | 0001045810-24-000264 |
| SBUX | 2015-04-09 | 2 for 1 | 0000829224-15-000038 |
| SHW | 2021-04-01 | 3 for 1 | 0000089800-21-000016 |
| TJX | 2012-02-03 | 2 for 1 | 0001193125-14-125980 |
| TJX | 2018-11-07 | 2 for 1 | 0000109198-20-000004 |
| TSLA | 2020-08-31 | 5 for 1 | 0000950170-22-019867 |
| TSLA | 2022-08-25 | 3 for 1 | 0000950170-22-019867 |
| UNP | 2008-05-29 | 2 for 1 | 0001193125-08-099209 |
| UNP | 2014-06-09 | 2 for 1 | 0000100885-15-000090 |
| V | 2015-03-19 | 4 for 1 | 0001193125-15-025534 |
| WMT | 2024-02-26 | 3 for 1 | 0000104169-24-000105 |

## Dividends: missing

No free source with clear permission was found for ex-dates and amounts. Filings give amounts per quarter, but no ex-dates.

Effects:

- All returns are **price changes only**. This applies to shares, the SPY fund and every strategy alike.
- High-dividend shares look worse than they were, by their dividend yield.
- On an ex-date, inputs and labels contain a small false fall, usually below 1%.

Possible solution: Alpha Vantage has a dividend endpoint. Its free plan allows 25 requests a day and needs the user's own key. Whether it may be stored is not stated, and whether the endpoint is free for all symbols was not tested.

## Spin-offs

They cannot be adjusted without judgement. Shares with a known spin-off since 2008, such as GE, Honeywell, 3M or IBM, were left out. Verizon's transfer of lines to Frontier in 2010 was small and is not adjusted.

## Errors found in the prices

Rows are left out through `exclude_prices` in `dataset.toml`, never corrected:

| Share | Date | Problem |
|---|---|---|
| ACN | Before 2011-12-30 | Prices ten times too high; the history starts later instead |
| DE | 2023-06-05 | High below the open |
| DE | 2024-05-27 | Price on a holiday |
| SCHW | 2008-09-19 | Low of 10.75 at a price near 25 |
| VZ | 2026-01-08 | Low of 10.60 at a price near 40 |

## Cross-checks on 2026-12-28

- **Calendar:** sessions from 2008 to 2026 match the dates of all 78 instruments.
- **Prices:** 100 days of IBM match Alpha Vantage's public example within 0.003%. Volumes differ by up to 2%.
- **Large moves:** NVDA +31.5% on 2026-11-23 and INTC -28.6% on 2026-10-30 were confirmed by news reports. The other 43 moves above 25% fall into known crises or earnings dates, but were not checked one by one.
