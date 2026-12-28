"""US company figures from the SEC's XBRL data, the secondary fundamentals source.

The SEC publishes these data for free use. It reports the day of a filing but not
the time, so a filing counts as public from the end of that day in New York.
"""

import time as clock
from datetime import date, datetime, time, timezone
from typing import Any, Dict, List, Mapping, Sequence
from zoneinfo import ZoneInfo

import pyarrow as pa
import requests

from qlib_bist.data import ProviderTerms

from .facts import FACTS_SCHEMA, ITEMS

_TICKERS = "https://www.sec.gov/files/company_tickers.json"
_FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{:010d}.json"
# The SEC asks clients to identify themselves and to stay below 10 requests a second.
_HEADERS = {"User-Agent": "personal-research-client/1.0"}
_PAUSE = 0.2
_FORMS = ("10-K", "10-K/A", "10-Q", "10-Q/A")
# Our item -> XBRL names in order of preference. The first one that a filing uses for a period is taken.
_TAGS: Dict[str, Sequence[str]] = {
    "revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"),
    "gross_profit": ("GrossProfit",),
    "operating_profit": ("OperatingIncomeLoss",),
    "depreciation": ("DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet"),
    "net_income": ("NetIncomeLoss",),
    "eps": ("EarningsPerShareBasic",),
    "operating_cash_flow": ("NetCashProvidedByUsedInOperatingActivities",),
    "capital_expenditure": ("PaymentsToAcquirePropertyPlantAndEquipment",),
    "total_assets": ("Assets",),
    "total_liabilities": ("Liabilities",),
    "equity": ("StockholdersEquity",),
    "cash": ("CashAndCashEquivalentsAtCarryingValue",),
    "shares_outstanding": ("CommonStockSharesOutstanding",),
}
_UNITS = {"eps": "USD/shares", "shares_outstanding": "shares"}


def parse_company_facts(instrument: str, answer: Mapping[str, Any], source: str) -> List[Dict[str, Any]]:
    """Convert one answer. Debt is left out, because companies report its parts under many different names."""
    reported = answer.get("facts", {}).get("us-gaap", {})
    rows: Dict[Any, Dict[str, Any]] = {}
    for item, tags in _TAGS.items():
        for tag in tags:
            for entry in reported.get(tag, {}).get("units", {}).get(_UNITS.get(item, "USD"), ()):
                if entry.get("form") not in _FORMS or ITEMS[item] != ("start" in entry):
                    continue
                start = date.fromisoformat(entry["start"]) if "start" in entry else None
                end, filed = date.fromisoformat(entry["end"]), date.fromisoformat(entry["filed"])
                if filed < end or (start is not None and start >= end):
                    continue
                published = datetime.combine(filed, time(23, 59, 59), ZoneInfo("America/New_York"))
                rows.setdefault(
                    (item, start, end, entry["accn"]),
                    {
                        "instrument_id": instrument,
                        "item": item,
                        "period_start": start,
                        "period_end": end,
                        "value": float(entry["val"]),
                        "currency": "USD",
                        "consolidated": True,
                        "purchasing_power_date": None,
                        "published_at": published.astimezone(timezone.utc),
                        "filing_id": entry["accn"],
                        "source": source,
                        "is_synthetic": False,
                    },
                )
    return list(rows.values())


class SecEdgarProvider:
    """Implements ``FundamentalsProvider`` for US companies that file 10-K and 10-Q reports."""

    terms = ProviderTerms(
        provider="SEC EDGAR",
        terms_url="https://www.sec.gov/search-filings/edgar-application-programming-interfaces",
        checked_on=date(2026, 12, 28),
        automated_access=True,
        local_storage=True,
        redistribution=True,
        commercial_use=True,
        evidence="Public data interface without a key; at most 10 requests a second. See docs/data/providers.md",
        cloud_processing=True,
    )

    def fetch(self, instruments: Sequence[str]) -> pa.Table:
        """Download the figures of the given tickers. A company without data gives no rows."""
        rows: List[Dict[str, Any]] = []
        with requests.Session() as session:
            session.trust_env = False

            def get(url: str) -> Any:
                clock.sleep(_PAUSE)
                response = session.get(url, headers=_HEADERS, timeout=30, allow_redirects=False)
                if response.status_code == 404:
                    return {}
                response.raise_for_status()
                return response.json()

            numbers = {entry["ticker"]: int(entry["cik_str"]) for entry in get(_TICKERS).values()}
            for instrument in instruments:
                if instrument in numbers:
                    url = _FACTS.format(numbers[instrument])
                    rows += parse_company_facts(instrument, get(url), url)
        return pa.Table.from_pylist(rows, schema=FACTS_SCHEMA)
