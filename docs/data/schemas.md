# Market data layer

Implemented in `qlib_bist/data/` and tested on an invented market. It has also processed daily prices of 77 US shares and one fund since 2008, but no BIST data.

```text
Local files -> import_dataset() \
                                 -> MarketData -> save_snapshot() -> export_qlib() -> init_qlib()
Provider    -> collect() -------/   schemas       quality checks     Qlib files       digests
                                                  Parquet, DuckDB
```

| File | Role |
|---|---|
| `schemas.py` | Column definitions and `MarketData`. The source of truth for every column |
| `importer.py` | Local CSV and Parquet files; see [import](import.md) |
| `providers.py`, `twelve_data.py` | Provider interface, terms of use, and the US adapter |
| `calendars.py` | Calendars from official holiday lists |
| `quality.py` | Checks, written as DuckDB queries |
| `membership.py` | Index members on a date, and bias disclosure |
| `store.py` | Immutable, hash-checked Parquet snapshots |
| `qlib_export.py` | Conversion to Qlib's binary format |

## Markets

`qlib_bist/markets.py` holds what differs between markets. One `MarketData`, one snapshot and one Qlib directory always hold one market, because Qlib supports one calendar at a time.

| Code | Exchanges | Currency | Benchmark | Settlement | Daily price limit |
|---|---|---|---|---|---|
| `BIST` | XIST | TRY | XU100 | T+2 | By segment |
| `NASDAQ` | XNAS | USD | IXIC | T+1 | None |
| `NYSE` | XNYS | USD | NYA | T+1 | None |
| `US` | XNAS, XNYS and ARCX | USD | SPX | T+1 | None |

- `register_market()` adds others.
- A portfolio has the currency of its market. Combining TRY and USD portfolios needs exchange rates, which are not implemented.
- `TransactionCosts` has no defaults: commissions depend on your broker, and levies change. US sales, for example, carry an SEC fee of USD 20.60 per million since 2026-04-04. `exchange_kwargs()` passes costs, lot size and price limits to a Qlib back-test.
- Benchmark codes are names only. Index levels must be imported as an instrument of kind `index`.
- Settlement, price steps and slippage are part of [the simulation](../research/simulation.md). Short-term US trading halts are not modelled.

## Tables

| Table | One row per | Notes |
|---|---|---|
| `instruments` | Instrument and ticker period | Shares, ETFs and indices. `instrument_id` survives ticker changes. Delisted shares stay in the table |
| `daily_prices` | Instrument and trading date | Raw prices in the market's currency; `volume` in shares |
| `trading_calendar` | Calendar day | Closed days are included; half days have their own type and times |
| `corporate_actions` | Event | Splits, bonus and rights issues, dividends, mergers, demergers |
| `index_membership` | Index, instrument and period | Built from announcements, with their time |
| `market_segments` | Instrument and period | BIST only: Yıldız, Ana, Alt, YİP, PÖİP |
| `price_limits` | Segment and period | BIST only. General rule; exceptions are not modelled |
| `provenance` | Source file or response | Provider, time, hash, terms, redistribution, synthetic flag |
| `quality_report` | Finding | Written next to the data in every snapshot |

Periods include `valid_from` and exclude `valid_to`.

## How known problems are handled

| Problem | Handling |
|---|---|
| Missing observations | Warning, because it may be a trading halt. Never filled in |
| Duplicates | Error, in every table |
| Impossible OHLC values | Error |
| Time zones | Timestamps without a zone are rejected. Dates are compared in the exchange's time zone |
| Holidays and half days | Explicit calendar. A price on a closed day, a missing calendar day or wrong session times is an error |
| Splits and dividends | Stored as events; prices stay raw. A move beyond the price limit without an event is a warning; for US shares, a move of more than 25% |
| Survivorship bias | `describe_universe` and its mandatory label; see [providers](providers.md) |
| Look-ahead bias | `announced_at` is required. An event or membership announced after it took effect is an error |

## Conversion to Qlib

| Topic | Rule |
|---|---|
| Price fields | `$open`, `$high`, `$low`, `$close`, `$vwap` = raw price x `$factor` |
| Volume | `$volume` = raw volume / `$factor`, so traded value is unchanged |
| Traded price | `$close / $factor`. Only this is a price in lira or dollars |
| Adjustment | Splits, bonus and rights issues and gross cash dividends, with the theoretical ex-price formula |
| Direction | Forward: the factor starts at 1. Later events never change earlier values, so files contain no hint of the future |
| Mergers and demergers | Refused; they cannot be adjusted without judgement |
| Missing sessions | Empty, which Qlib treats as suspended |
| Instrument lists | `all` (tradable), `indices`, and one per index with point-in-time periods |
| Synthetic data | Marked in the manifest, in the return value of `init_qlib()` and in the tags of every experiment run |

`init_qlib()` accepts only directories written by `export_qlib()` whose digests match.

Known limits:

- Applying `announced_at` when features are computed is up to later phases; the layer only guarantees that the value exists and is plausible.
- A dividend usually moves the price by less than the limit, so a missing dividend is normally not detected.
- Nothing forces code to call `describe_universe`. No reporting code exists yet; when it is written, it must require a `UniverseDisclosure`.
- Late corrections by a source are visible only by comparing snapshots.
- Dividends are adjusted gross, as if reinvested. Taxes are ignored.
- Qlib stores 32-bit numbers, so values are exact to about seven digits.
- Digests detect accidental changes, not someone who also rewrites the manifest.
