"""Reported figures, one row per figure and filing.

The same figure can be published several times: first in the original report,
later corrected, and again as the comparison figure of the next report. All
versions are kept. ``as_known`` picks what was public at a given moment, so a
later correction never reaches an earlier decision.

Under TMS 29 (IAS 29), Turkish companies state all figures of a report, including
last year's, in the purchasing power of its closing date. ``purchasing_power_date``
records that date. Figures with different dates cannot be compared or added.
"""

from datetime import date, datetime
from pathlib import Path
from typing import List, Protocol, Sequence

import pandas as pd
import pyarrow as pa
import pyarrow.csv as pa_csv
import pyarrow.parquet as pq

from qlib_bist.data import ProviderTerms

# Item -> whether it covers a period (True) or a closing date (False).
ITEMS = {
    "revenue": True,
    "gross_profit": True,
    "operating_profit": True,
    "depreciation": True,
    "net_income": True,  # attributable to the owners of the parent
    "eps": True,  # basic, in currency per share
    "operating_cash_flow": True,
    "capital_expenditure": True,  # as a positive number
    "total_assets": False,
    "total_liabilities": False,
    "equity": False,
    "debt": False,  # interest-bearing, short and long term
    "cash": False,
    "shares_outstanding": False,
}

_UTC = pa.timestamp("us", tz="UTC")
FACTS_SCHEMA = pa.schema(
    [
        pa.field("instrument_id", pa.string(), nullable=False),
        pa.field("item", pa.string(), nullable=False),
        pa.field("period_start", pa.date32()),  # empty for closing dates
        pa.field("period_end", pa.date32(), nullable=False),
        pa.field("value", pa.float64(), nullable=False),
        pa.field("currency", pa.string(), nullable=False),
        pa.field("consolidated", pa.bool_(), nullable=False),
        pa.field("purchasing_power_date", pa.date32()),  # empty: not adjusted for inflation
        pa.field("published_at", _UTC, nullable=False),
        pa.field("filing_id", pa.string(), nullable=False),
        pa.field("source", pa.string(), nullable=False),
        pa.field("is_synthetic", pa.bool_(), nullable=False),
    ]
)
_KEY = ["instrument_id", "item", "period_start", "period_end", "consolidated", "purchasing_power_date"]


class FundamentalsProvider(Protocol):
    """A source of financial statements, for example KAP or SEC EDGAR."""

    @property
    def terms(self) -> ProviderTerms: ...

    def fetch(self, instruments: Sequence[str]) -> pa.Table:
        """Return rows in ``FACTS_SCHEMA``. What is not reported is left out, never estimated."""


def collect_facts(provider: FundamentalsProvider, instruments: Sequence[str]) -> pa.Table:
    """Fetch figures after checking that the provider's terms allow collecting and storing them."""
    provider.terms.require_collection_allowed()
    return check_facts(provider.fetch(instruments))


def check_facts(table: pa.Table) -> pa.Table:
    """Return the table in the exact schema, or raise ``ValueError`` naming the problem."""
    if set(table.column_names) != set(FACTS_SCHEMA.names):
        raise ValueError(f"The columns must be exactly {', '.join(FACTS_SCHEMA.names)}")
    table = table.select(FACTS_SCHEMA.names)
    kind = table.schema.field("published_at").type
    if table.num_rows and not (pa.types.is_timestamp(kind) and kind.tz):
        raise ValueError("published_at needs a time zone")
    for field in FACTS_SCHEMA:
        if not field.nullable and table[field.name].null_count:
            raise ValueError(f"{field.name}: empty values are not allowed")
    table = table.cast(FACTS_SCHEMA)
    problems: List[str] = []
    seen = set()
    for row in table.to_pylist():
        name = f"{row['instrument_id']} {row['item']} {row['period_end']} in {row['filing_id']}"
        if row["item"] not in ITEMS:
            problems.append(f"{name}: unknown item")
            continue
        if ITEMS[row["item"]] != (row["period_start"] is not None):
            problems.append(f"{name}: period_start does not fit the item")
        elif row["period_start"] is not None and row["period_start"] >= row["period_end"]:
            problems.append(f"{name}: the period ends before it starts")
        if row["value"] != row["value"] or abs(row["value"]) == float("inf"):
            problems.append(f"{name}: not a number")
        if row["published_at"].date() < row["period_end"]:
            problems.append(f"{name}: published before the period ended")
        power = row["purchasing_power_date"]
        if power is not None and power < row["period_end"]:
            problems.append(f"{name}: purchasing power date before the end of the period")
        key = (*(row[column] for column in _KEY), row["filing_id"])
        if key in seen:
            problems.append(f"{name}: duplicate")
        seen.add(key)
    if problems:
        raise ValueError(f"{len(problems)} problems: " + "; ".join(problems[:10]))
    return table


def read_facts(path: Path) -> pa.Table:
    """Read a CSV or Parquet file that the user is authorised to use."""
    path = Path(path)
    if path.suffix == ".parquet":
        return check_facts(pq.read_table(path))
    if path.suffix != ".csv":
        raise ValueError("Only .csv and .parquet are supported")
    options = pa_csv.ConvertOptions(
        column_types={field.name: field.type for field in FACTS_SCHEMA},
        null_values=[""],
        strings_can_be_null=True,
        timestamp_parsers=[pa_csv.ISO8601],
    )
    return check_facts(pa_csv.read_csv(path, convert_options=options))


def as_known(facts: pa.Table, moment: datetime) -> pd.DataFrame:
    """Return the latest version of every figure published by ``moment``."""
    if moment.tzinfo is None:
        raise ValueError("The moment needs a time zone")
    table = facts.to_pandas(date_as_object=True)
    table = table[table["published_at"] <= pd.Timestamp(moment)]
    return (
        table.sort_values(["published_at", "filing_id"])
        .drop_duplicates(_KEY, keep="last")
        .sort_values(["instrument_id", "item", "period_end", "published_at"])
        .reset_index(drop=True)
    )


def days_between(start: date, end: date) -> int:
    """Return the length of a period, both ends included."""
    return (end - start).days + 1
