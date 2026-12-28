# Market data providers

Research date: 2026-12-28. Only public pages were read. No account was created, nothing was bought, and no market data was collected. Terms are summarised by a non-lawyer; check them again before relying on them.

"Not verified" means that no primary source could be read, not that the answer is no.

## Conclusion

**No free source was found whose terms clearly allow automated collection and storage of BIST share prices.** The project therefore has no real data provider yet.

| Priority | Route | Cost | What is missing |
|---|---|---|---|
| 1 (recommended) | Borsa İstanbul's own daily bulletins and index notices, **with written permission** for personal, non-commercial research | Free to view | Permission to download automatically and store |
| 2 | Borsa İstanbul DataStore, the official shop for historical data | Not verified | Price, licence and product list, visible only in a browser |
| 3 | Twelve Data, Grow plan | USD 29 per month | Budget approval. History depth and delisted shares not verified |
| Now | Synthetic data | Free | Nothing, but it says nothing about the market |

Yahoo Finance is not recommended, although it is the usual choice: its terms prohibit automated access without permission.

## Comparison: prices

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

## Comparison: other sources

| Source | Useful for | Access and terms |
|---|---|---|
| KAP data service (REST API) | Disclosures, company and security lists, status of corporate actions | Requires a data distribution contract with Borsa İstanbul, then approval by IP address. High-volume requests to the website are not accepted |
| MKK API Portal | 12 KAP services in a test environment | Announced as free in January 2025; account approval needed. The portal did not load, so production terms, limits and history are not verified |
| KAP and MKK websites | Reading single disclosures | MKK's notice prohibits copying and storing without written permission |
| TCMB EVDS | Macro series. A BIST index series was not confirmed | Free. Data may be used and published with attribution, but may not be charged on to users. Limits on requests may apply. Data from outside bodies remains their responsibility |
| İş Yatırım website | Viewing prices | Copying prohibited; states that BIST data may not be republished |
| EODHD | None | No Turkish exchange in its list |
| Marketstack, Alpha Vantage, Financial Modeling Prep | Unknown | BIST coverage not verified |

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

## Before adding a provider

1. Read the current terms and record them in `ProviderTerms`, quoting the clause or attaching the permission.
2. Leave anything unclear as `None`. `collect` refuses to run unless automated access and local storage are both `True`.
3. Get the user's approval for any cost, account or contract.
4. Keep the data in `var/`. Never commit it.

## Sources

- Yahoo: [terms](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html) (sections 2(d), 2(e), 2(h), 2(m)), [exchanges and delays](https://help.yahoo.com/kb/SLN2310.html), [historical data download](https://help.yahoo.com/kb/finance-app-for-web/download-historical-data-yahoo-finance-sln2311.html), [yfinance](https://github.com/ranaroussi/yfinance)
- Borsa İstanbul: [copyright notice](https://www.borsaistanbul.com/telif-hakki-ve-cekince-ihbari), [historical data sales](https://www.borsaistanbul.com/veriler/gecmise-donuk-veri-satisi), [DataStore](https://datastore.borsaistanbul.com/), [daily bulletins](https://www.borsaistanbul.com/veriler/gunluk-bulten), [data products](https://www.borsaistanbul.com/veriler/veri-yayini/veri-yayin-urunleri), [fee table](https://www.borsaistanbul.com/files/borsa-istanbul-ucretlendirme-tablosu.pdf)
- BIST indices: [notice archive](https://www.borsaistanbul.com/endeksler/endeks-duyurulari), [Q3 2013](https://www.borsaistanbul.com/duyuru/12189/2013-yili-ucuncu-uc-aylik-donemi-icin-bist-pay-endeksleri-kapsaminda-yer-alacak-paylarda-degisiklik-yapilmistir), [Q3 2018](https://www.borsaistanbul.com/duyuru/12512/2018-yili-ucuncu-uc-aylik-donemi-icin-bist-pay-endeksleri-kapsaminda-yer-alacak-paylarda-degisiklik-yapilmistir), [current members](https://www.borsaistanbul.com/files/endeks_agirlik_ds_genel.csv), [rules](https://www.borsaistanbul.com/files/bist-pd-agirlikli-pay-endeksleri-ks-tr-2026-ekim-temiz.pdf), [review calendar](https://www.borsaistanbul.com/endeksler/endeks-donemsel-takvimleri)
- Twelve Data: [XIST](https://twelvedata.com/exchanges/XIST), [pricing](https://twelvedata.com/pricing), [terms](https://twelvedata.com/terms)
- KAP and MKK: [KAP REST API](https://kap.org.tr/tr/api/about/content-file/8a019492945fbe080194b26d8bed4873), [API Portal announcement](https://www.mkk.com.tr/haberler/mkk-api-portal-yayinda), [MKK copyright notice](https://www.mkk.com.tr/sites/default/files/2026-09/telif-hakki-ve-cekince-ihbari.pdf)
- Others: [EVDS terms](https://evds3.tcmb.gov.tr/igmevdsms-dis/documents/showDocument?docId=18), [İş Yatırım](https://www.isyatirim.com.tr/tr-tr/analiz/hisse/Sayfalar/Tarihsel-Fiyat-Bilgileri.aspx), [EODHD exchanges](https://eodhd.com/list-of-stock-markets), [Marketstack](https://marketstack.com/pricing), [Alpha Vantage](https://www.alphavantage.co/documentation/)
