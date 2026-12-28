# Market data providers

Research date: 2026-12-28. Only public pages were read. No account was created, nothing was bought, and no price data was collected. Terms are summarised by a non-lawyer; check them again before relying on them.

"Not verified" means that no primary source could be read, not that the answer is no.

## Conclusion

| Market | Recommendation | Cost |
|---|---|---|
| US (NASDAQ, NYSE) | **Twelve Data, free Basic plan**, through its official API. Implemented in `qlib_bist/data/twelve_data.py`, tested with a real key on 2026-12-28 | Free |
| BIST | **No free source with clear permission was found.** Import files you are authorised to use, and ask Borsa İstanbul for permission | Free, if granted |

For BIST, in order of preference:

| Priority | Route | Cost | What is missing |
|---|---|---|---|
| 1 | Borsa İstanbul's own daily bulletins and index notices, **with written permission** for personal, non-commercial research | Free to view | Permission to download automatically and store |
| 2 | Borsa İstanbul DataStore, the official shop for historical data | Paid, not verified | Price, licence and product list, visible only in a browser |
| 3 | Twelve Data, Grow plan | USD 29 per month | Budget approval. History depth and delisted shares not verified |

A detailed report on BIST sources in Turkish, with the steps the user has to take: [bist-veri-kaynaklari.md](bist-veri-kaynaklari.md).

Yahoo Finance is not recommended for either market, although it is the usual choice: its terms prohibit automated access without permission. That the use is personal does not change this.

## Processing in the cloud

Permission to use data on one's own computer does not automatically cover Google Colab. `ProviderTerms.cloud_processing` records the answer. `python -m qlib_bist.colab data` refuses real data without a stated permission, and Twelve Data always.

| Source | Cloud processing |
|---|---|
| Twelve Data | Not mentioned in the terms of 2026-11-28 (sections 1, 2.2, 2.3), so not allowed here |
| TCMB EVDS | Not restricted; use and publication are allowed with attribution |
| SEC EDGAR | Not restricted |
| Borsa İstanbul, KAP, DataStore | Not verified. Ask together with the permission to store |

## US market

| Source | Official API | Personal research | Local storage | Free limits | Verdict |
|---|---|---|---|---|---|
| **Twelve Data Basic** | Yes | Yes: "Backtesting and research" is listed for personal use | Yes: "store Data solely for Internal Use", and data may be kept after the plan ends | 8 a minute, 800 a day, 5,000 days per request | **Usable** |
| Alpha Vantage | Yes | Yes: "personal, non-commercial use", including research | Not mentioned | 25 a day; only the last 100 days are free | Too little history |
| Tiingo Starter | Yes | Yes | **Prohibited** on the free plan | 500 symbols a month, 1,000 requests a day | Not usable |
| Alpaca Basic | Yes | Data terms not verified | Not verified | 200 a minute, since 2016, IEX only for live data | Excluded: needs credentials from a broker |
| Yahoo Finance | No | Automated access needs prior permission | Not stated | n/a | Not usable |
| Stooq | No | Reported as personal use only; its terms page could not be read directly | Not verified | Reported to need a key obtained through a CAPTCHA | Not usable for automation |
| Nasdaq Data Link, WIKI Prices | Yes | Described as public domain | Described as public domain | Ended in April 2018; reports differ on whether it still exists | Possible manual import, after checking |
| Kaggle and Hugging Face datasets | No | Open licence labels, but the data mostly comes from Yahoo | The uploader cannot grant rights they do not have | n/a | Not usable |
| SEC EDGAR | Yes | Yes | Yes | 10 requests a second | Company filings only, no prices |

What the free Twelve Data plan does not give:

- **Splits and dividends.** Both need the Grow plan; only the trial symbol AAPL answers. Splits come from [company filings](us-corporate-actions.md); dividends are missing. Reconstructing them by comparing adjusted and raw prices was rejected, because it would work around a limit of the plan.
- **Delisted shares.** Not confirmed. Without them, a US universe has survivorship bias.
- **Historical index members.** No source with verified rights was found.
- **Known history depth.** Not stated for daily data. Daily prices since 2008 were available for all 78 instruments requested, and since 1980 for Apple.
- **Permission to show or pass on the data.** Prices, charts and signals are for you alone.

BIST holidays and half days for 2018 to 2027 are built in, from the yearly tables of Borsa İstanbul, plus the closure of 8 to 14 February 2023. US holidays and half days are built in: from official NYSE announcements for 2024 to 2027, and from the published rules for 2008 to 2023.

## BIST: prices

| | Yahoo Finance / yfinance | Borsa İstanbul website | Borsa İstanbul DataStore | Twelve Data |
|---|---|---|---|---|
| BIST symbols | `.IS` suffix; completeness and delisted shares not verified | All traded shares in daily bulletins | Not verified | XIST listed; number and delisted shares not verified |
| History | Not verified | Bulletins from 2011-08-22, older ones in an archive | Not verified | Not verified for XIST |
| OHLCV | Yes | Bulletin fields not verified | Not verified | Time series and end of day |
| Delay | 15 minutes, data from ICE Data Services | End of day | Historical | End of day |
| Dividends and splits | Dividends and splits shown; yfinance adjusts prices by default | Corporate action data is a licensed product | Not verified | Endpoints exist, from the Grow plan |
| Historical index members | No | **Yes, as notices since 2013** (below) | Not verified | Not found |
| API | None official; yfinance is unofficial | None found | Not verified | Official |
| Rate limits | Not documented; "high volume activity" needs consent | Not documented | Not verified | Free: 8 credits a minute, 800 a day. Grow: 55 a minute |
| Personal research | Manual viewing. **Automated access needs prior permission** | "Only for information". **Copying and storing need written permission** | Not verified | Yes, internal use |
| Commercial use | Prohibited without permission | Needs permission | Not verified | Business plans; non-US prices need extra approval |
| Redistribution | Prohibited | Prohibited without permission | Not verified | Separate agreement |
| Price | Viewing is free. The website's download needs a Gold subscription | Free to view | Not verified | Free plan **excludes** BIST. Grow USD 29 a month |
| Reliability | No guarantee; breaks when Yahoo changes its site | Authoritative | Authoritative | Commercial service; BIST quality not tested |
| After cancellation | n/a | n/a | Not verified | Data must be deleted within 30 days |

A search result quoted DataStore end-of-day prices of 50 TL per market and month, with academic discounts. The page behind it could not be opened and has no known date, so do not rely on that figure.

## BIST: other sources

| Source | Useful for | Access and terms |
|---|---|---|
| KAP data service (REST API) | Disclosures, company and security lists, status of corporate actions | Requires a data distribution contract with Borsa İstanbul, then approval by IP address. High-volume requests to the website are not accepted |
| MKK API Portal | 12 KAP services in a test environment | Announced as free in January 2025; account approval needed. The portal did not load, so production terms, limits and history are not verified |
| KAP and MKK websites | Reading single disclosures | MKK's notice prohibits copying and storing without written permission |
| TCMB EVDS | Macro series. A BIST index series was not confirmed | Free. Data may be used and published with attribution, but may not be charged on to users. Limits on requests may apply. Data from outside bodies remains their responsibility. Not implemented yet |
| İş Yatırım website | Viewing prices | Copying prohibited; states that BIST data may not be republished |
| EODHD | None | No Turkish exchange in its list |
| Marketstack, Alpha Vantage, Financial Modeling Prep | Unknown | BIST coverage not verified |
| Mostly Right, `turkish-stocks` | Prices and KAP figures since 2016 | Compiled from third parties; the origin of the prices is not named, and no licence for this data set was found. Not used |
| [Mendeley Data](https://doi.org/10.17632/pwj54b5f2z.1) | Yearly statements of 460 companies, 2014 to 2025 | CC BY 4.0, but taken from İş Yatırım, whose site prohibits copying. No publication dates, no banks or holdings. Not used |
| [UCI Istanbul Stock Exchange](https://archive.ics.uci.edu/dataset/247/istanbul+stock+exchange) | None | CC BY 4.0, but index returns for 2009 to 2011 only |

## Historical BIST 100 membership

**It can probably be reconstructed, but that has not been done.**

- Borsa İstanbul's notice archive goes back to 2013-06-21. Two quarterly notices were opened, for Q3 2013 and Q3 2018; both list additions to and removals from BIST 100.
- A current member and weight file is published. The copy seen was dated 2026-09-30.
- Working back from the current list through every notice would give membership from 2013-07-01.

Obstacles:

1. The website's terms do not allow storing the information without written permission.
2. The 2013 notice uses company names, not tickers, so a verified name mapping is needed.
3. Changes between quarterly reviews (delistings, mergers, market transfers) must also be found. No such BIST 100 notice was located, and the archive was not read in full.
4. Nothing before July 2013 was found.

Until this is solved, no back-test on BIST 100 may be shown as unbiased. `describe_universe` enforces the check: it requires exactly 100 members in every session, membership announced before it took effect, prices for members that later left, and no data errors. Otherwise its label says `BIASED UNIVERSE`. It cannot detect a wrong but complete list, so a reconstruction also needs manual sampling against the notices.

## Data distribution agreement, read on 2026-12-28

[Version 21.a](https://www.borsaistanbul.com/veriler/veri-yayini/borsa-istanbul-veri-dagitim-sozlesmesi) with its annexes. A distributor is a legal entity (2.7). A private subscriber may use data for personal purposes only and may not pass them on (annex 1, 6.2). Derived data and non-display use, whose examples include investment analysis, are granted to distributors after signature and approval (annex 1, 8.1 to 8.3). Exports from a broker are therefore **not used** here until Borsa İstanbul confirms it in writing. Details in Turkish: [report](bist-veri-kaynaklari.md#sözleşme-ne-diyor).

## News

TCMB's press releases are the only approved feed; see [news](../research/news.md#sources).

## Before adding a provider

1. Read the current terms and record them in `ProviderTerms`, quoting the clause or attaching the permission.
2. Leave anything unclear as `None`. `collect` refuses to run unless automated access and local storage are both `True`.
3. Get the user's approval for any cost, account or contract.
4. Keep the data in `var/`. Never commit it.

## Sources

- Yahoo: [terms](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html) (sections 2(d), 2(e), 2(h), 2(m)), [exchanges and delays](https://help.yahoo.com/kb/SLN2310.html), [historical data download](https://help.yahoo.com/kb/finance-app-for-web/download-historical-data-yahoo-finance-sln2311.html), [yfinance](https://github.com/ranaroussi/yfinance)
- Borsa İstanbul: [copyright notice](https://www.borsaistanbul.com/telif-hakki-ve-cekince-ihbari), [historical data sales](https://www.borsaistanbul.com/veriler/gecmise-donuk-veri-satisi), [DataStore](https://datastore.borsaistanbul.com/), [daily bulletins](https://www.borsaistanbul.com/veriler/gunluk-bulten), [data products](https://www.borsaistanbul.com/veriler/veri-yayini/veri-yayin-urunleri), [fee table](https://www.borsaistanbul.com/files/borsa-istanbul-ucretlendirme-tablosu.pdf)
- BIST indices: [notice archive](https://www.borsaistanbul.com/endeksler/endeks-duyurulari), [Q3 2013](https://www.borsaistanbul.com/duyuru/12189/2013-yili-ucuncu-uc-aylik-donemi-icin-bist-pay-endeksleri-kapsaminda-yer-alacak-paylarda-degisiklik-yapilmistir), [Q3 2018](https://www.borsaistanbul.com/duyuru/12512/2018-yili-ucuncu-uc-aylik-donemi-icin-bist-pay-endeksleri-kapsaminda-yer-alacak-paylarda-degisiklik-yapilmistir), [current members](https://www.borsaistanbul.com/files/endeks_agirlik_ds_genel.csv), [rules](https://www.borsaistanbul.com/files/bist-pd-agirlikli-pay-endeksleri-ks-tr-2026-ekim-temiz.pdf), [review calendar](https://www.borsaistanbul.com/endeksler/endeks-donemsel-takvimleri)
- Twelve Data: [XIST](https://twelvedata.com/exchanges/XIST), [pricing](https://twelvedata.com/pricing), [terms](https://twelvedata.com/terms) (2.2, 2.3, 16), [what each plan allows](https://support.twelvedata.com/en/articles/18932660-how-you-can-use-the-data), [US data](https://support.twelvedata.com/en/articles/9935903-us-stock-market-data)
- US market: [Alpha Vantage terms](https://www.alphavantage.co/terms_of_service/), [Tiingo terms](https://www.tiingo.com/tos) (1.6), [Alpaca](https://docs.alpaca.markets/docs/about-market-data-api), [WIKI Prices](https://data.nasdaq.com/databases/WIKIP), [SEC](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), [NYSE calendar](https://ir.theice.com/press/news-details/2025/NYSE-Group-Announces-2026-2027-and-2028-Holiday-and-Early-Closings-Calendar/default.aspx)
- KAP and MKK: [KAP REST API](https://kap.org.tr/tr/api/about/content-file/8a019492945fbe080194b26d8bed4873), [API Portal announcement](https://www.mkk.com.tr/haberler/mkk-api-portal-yayinda), [MKK copyright notice](https://www.mkk.com.tr/sites/default/files/2026-09/telif-hakki-ve-cekince-ihbari.pdf)
- Others: [EVDS terms](https://evds3.tcmb.gov.tr/igmevdsms-dis/documents/showDocument?docId=18), [İş Yatırım](https://www.isyatirim.com.tr/tr-tr/analiz/hisse/Sayfalar/Tarihsel-Fiyat-Bilgileri.aspx), [EODHD exchanges](https://eodhd.com/list-of-stock-markets), [Marketstack](https://marketstack.com/pricing), [Alpha Vantage](https://www.alphavantage.co/documentation/)
