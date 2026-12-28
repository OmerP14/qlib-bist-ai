# Market data layer

Implemented in `qlib_bist/data/` and tested on an invented market only. It has never processed real BIST data, and there is no export to Qlib's binary format yet.

```text
Provider -> collect() -> MarketData -> check_quality() -> save_snapshot() -> open_database()
            terms check   schema check   errors block saving   Parquet          DuckDB
```

| File | Role |
|---|---|
| `schemas.py` | Column definitions and `MarketData`. The source of truth for every column |
| `providers.py` | `MarketDataProvider` interface and `ProviderTerms` |
| `quality.py` | Checks, written as DuckDB queries |
| `membership.py` | Index members on a date, and bias disclosure |
| `store.py` | Immutable, hash-checked Parquet snapshots |

## Tables

| Table | One row per | Notes |
|---|---|---|
| `instruments` | Instrument and ticker period | `instrument_id` survives ticker changes. Delisted shares stay in the table |
| `daily_prices` | Instrument and trading date | Raw prices in lira; `volume` in shares |
| `trading_calendar` | Calendar day | Closed days are included; half days have their own type and times |
| `corporate_actions` | Event | Splits, bonus and rights issues, dividends, mergers, demergers |
| `index_membership` | Index, instrument and period | Built from announcements, with their time |
| `market_segments` | Instrument and period | Yıldız, Ana, Alt, YİP, PÖİP |
| `price_limits` | Segment and period | General rule only; exceptions are not modelled |
| `provenance` | Source file or response | Provider, time, hash, terms, redistribution, synthetic flag |
| `quality_report` | Finding | Written next to the data in every snapshot |

Periods include `valid_from` and exclude `valid_to`.

## How known problems are handled

| Problem | Handling |
|---|---|
| Missing observations | Warning, because it may be a trading halt. Never filled in |
| Duplicates | Error, in every table |
| Impossible OHLC values | Error |
| Time zones | Timestamps without a zone are rejected. Dates are compared in Istanbul time |
| Holidays and half days | Explicit calendar. A price on a closed day, a missing calendar day or wrong session times is an error |
| Splits and dividends | Stored as events; prices stay raw. A move beyond the price limit without an event is a warning |
| Survivorship bias | `describe_universe` and its mandatory label; see [providers](providers.md) |
| Look-ahead bias | `announced_at` is required. An event or membership announced after it took effect is an error |

Known limits:

- Applying `announced_at` when features are computed is up to later phases; the layer only guarantees that the value exists and is plausible.
- A dividend usually moves the price by less than the limit, so a missing dividend is normally not detected.
- Nothing forces code to call `describe_universe`. No reporting code exists yet; when it is written, it must require a `UniverseDisclosure`.
- Late corrections by a source are visible only by comparing snapshots.
- Price adjustment for splits and dividends belongs to Phase 3.
