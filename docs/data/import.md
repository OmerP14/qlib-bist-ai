# Importing local data

Use this for data you are authorised to store and use. Nothing is downloaded, and nothing is guessed: a file is imported exactly or refused with a reason.

## Steps

1. Copy the [template directory](template/) to a place outside the repository, or into `var/`.
2. Replace the example rows and fill in `dataset.toml`. Set `is_synthetic` to `false` only for real market data.
3. Import, then convert for Qlib:

```powershell
.venv\Scripts\python.exe -m qlib_bist.data import C:\path\to\dataset my-data-2026-12
.venv\Scripts\python.exe -m qlib_bist.data export my-data-2026-12
```

The first command prints the quality report and saves a snapshot in `var/data/snapshots/`. The second writes a Qlib directory to `var/data/qlib/`. In code, pass it to `init_qlib()`.

Names cannot be reused. To correct data, import it again under a new name.

## Files

| File | Required | Without it |
|---|---|---|
| `dataset.toml` | Yes | |
| `instruments` | Yes | |
| `daily_prices` | Yes | |
| `trading_calendar` | Yes, or `builtin_calendar`: 2018 to 2027 for BIST, 2008 to 2027 for US markets | |
| `corporate_actions` | No | Warning: splits and dividends look like losses |
| `index_membership` | No | Warning: no unbiased index universe |
| `market_segments`, `price_limits` | No; BIST only | Warning: price limits cannot be checked or simulated |

Each table is one file, `.csv` or `.parquet`. Any other file in the directory is an error, so a misspelt name cannot be overlooked.

## CSV rules

- UTF-8, comma as separator, point as decimal sign, one header line with exactly the columns of the template.
- An empty field means "unknown". `NA`, `-` or `n/a` are errors.
- Dates as `2024-01-02`. `announced_at` with a time zone, for example `2024-01-02T18:30:00+03:00`.
- `open_time` and `close_time` are exchange clock times, for example `10:00`. List closed days too, without times.
- Prices as traded, **not adjusted**. Adjusted prices would be adjusted twice.
- `volume` in shares, as a whole number.
- `valid_to` is the first day on which something is no longer valid. For a delisted share, that is the day after its last trading day.
- `instrument_id` never changes, even if the ticker does. Use capital letters, digits, `.`, `_` and `-`.
- `share_ratio` is shares held after the event for each share held before: 2 for a 2-for-1 split, 1.5 for a 50% bonus issue.
- For a rights issue, `share_ratio` covers the new shares only, and `subscription_price` is required.
- `cash_per_share` is the gross dividend per share held before the event.

Parquet files use the column names and types in `qlib_bist/data/schemas.py`, without `provenance_id`.

## Known errors in a source

List wrong price rows in `dataset.toml`. They are left out, never corrected, and stay visible as missing in the quality report:

```toml
[exclude_prices.DE]
2023-06-05 = "the high is below the open"
```

## Protection

- Only CSV and Parquet are read. Pickle, HDF5 and other formats that can run code are refused.
- Limits: 256 MB per file, 1 GB for an uncompressed Parquet file.
- The SHA-256 of every file is recorded. If `dataset.toml` lists digests, they must match.
- Snapshots and Qlib directories are checked against their digests each time they are loaded.
- `authorisation` is your own statement. The software cannot check it.

## US prices from Twelve Data

`download` works like `import`, but fetches daily prices for the shares listed in `instruments`. Read [the terms](providers.md#us-market) first. The data is for your own use only.

1. Create a free Basic account at twelvedata.com and copy the API key.
2. Prepare a dataset directory with `market = "US"` and without `daily_prices`. It must not be synthetic.
3. Add the key to `.env` in the repository root, which Git ignores: `TWELVE_DATA_API_KEY=...`
4. Download. Use a period that ends before today:

```powershell
.venv\Scripts\python.exe -m qlib_bist.data download C:\path\to\us-dataset us-2025 --start 2025-01-02 --end 2025-12-31
```

- One request per share, 7 per minute. The free plan allows 800 a day. The program limits each run, but does not count across runs; at the limit, the service refuses and the download stops without saving.
- Answers are kept in `var/data/responses/`. Repeating a download costs no requests, and an interrupted one continues where it stopped.
- Splits and dividends are not in the free plan. Add them in `corporate_actions`; see [US corporate actions](us-corporate-actions.md). A move of more than 25% without one is reported.
- Use `XNAS`, `XNYS` or, for most ETFs, `ARCX` as the exchange. The service reports Nasdaq segments such as `XNGS`; the adapter accepts them.
