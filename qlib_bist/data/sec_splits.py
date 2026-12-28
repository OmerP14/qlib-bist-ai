"""Share splits from company filings, confirmed by raw prices.

Twelve Data's free plan has no splits. US companies report the ratio in their
filings, which the SEC publishes as open data, but not the ex-date. A split is
accepted only where both sources agree: a reported ratio, and an overnight price
change of that size near the reported date. Everything else is returned for
review and is never adjusted automatically.
"""

import time
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Mapping, NamedTuple, Sequence, Tuple

import numpy as np
import pandas as pd
import requests

_TICKERS = "https://www.sec.gov/files/company_tickers.json"
_CONCEPT = "https://data.sec.gov/api/xbrl/companyconcept/CIK{:010d}/us-gaap/StockholdersEquityNoteStockSplitConversionRatio1.json"
# The SEC asks clients to identify themselves and to stay below 10 requests a second.
_HEADERS = {"User-Agent": "personal-research-client/1.0"}
_PAUSE = 0.2
_REVIEW = np.log(1.25)  # overnight changes that need an explanation
_TOLERANCE = 0.15  # ordinary overnight movement on top of the split, as a logarithm
_BEFORE, _AFTER = timedelta(days=200), timedelta(days=400)  # reported dates vary: declaration, ex-date or period end


class RatioFact(NamedTuple):
    """A ratio from one filing: shares after the split per share before."""

    ratio: float
    end: date
    accession: str


def fetch_ratios(symbols: Iterable[str]) -> Dict[str, List[RatioFact]]:
    """Download the reported ratios of each symbol. A company without this item gets an empty list."""
    with requests.Session() as session:
        session.trust_env = False

        def get(url: str) -> Any:
            time.sleep(_PAUSE)
            response = session.get(url, headers=_HEADERS, timeout=30, allow_redirects=False)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()

        numbers = {entry["ticker"]: int(entry["cik_str"]) for entry in get(_TICKERS).values()}
        result = {}
        for symbol in symbols:
            answer = get(_CONCEPT.format(numbers[symbol])) if symbol in numbers else None
            units = answer["units"].values() if answer else ()
            result[symbol] = [
                RatioFact(float(item["val"]), date.fromisoformat(item["end"]), item["accn"])
                for unit in units
                for item in unit
            ]
    return result


def confirm_splits(
    prices: pd.DataFrame, facts: Mapping[str, Sequence[RatioFact]]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Return confirmed splits, and large overnight changes without a matching filing.

    ``prices`` has the columns instrument_id, date, open and close, not adjusted.
    """
    confirmed, unexplained = [], []
    for code, table in prices.sort_values("date").groupby("instrument_id"):
        change = np.log(table["open"].to_numpy()[1:] / table["close"].to_numpy()[:-1])
        for position in np.flatnonzero(np.abs(change) > _REVIEW):
            day, move = table["date"].iloc[position + 1], change[position]
            matches = [
                fact
                for fact in facts.get(code, ())
                if fact.ratio > 0
                and abs(np.log(fact.ratio)) > _REVIEW
                and abs(move + np.log(fact.ratio)) < _TOLERANCE
                and day - _BEFORE <= fact.end <= day + _AFTER
            ]
            if matches:
                best = min(matches, key=lambda fact: (abs(fact.end - day), fact.accession))
                confirmed.append(
                    {"instrument_id": code, "ex_date": day, "share_ratio": best.ratio, "accession": best.accession}
                )
            else:
                unexplained.append({"instrument_id": code, "date": day, "ratio": float(np.exp(-move))})
    return confirmed, unexplained
