"""Daily US prices from Twelve Data's official API, free Basic plan.

The user needs an own API key. The plan is for personal, non-commercial use: the
data must not be shown or passed to anyone else. It does not include splits,
dividends or BIST, so those tables have to come from elsewhere.

The automated tests use invented responses. The format was checked against the live
service on 2026-12-28.
"""

import hashlib
import json
import os
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional
from zoneinfo import ZoneInfo

import pyarrow as pa
import requests

from qlib_bist.config.paths import REPOSITORY_ROOT

from .importer import IMPORTABLE, LocalDataset
from .providers import ProviderTerms
from .schemas import SCHEMAS

API_KEY_VARIABLE = "TWELVE_DATA_API_KEY"
_URL = "https://api.twelvedata.com/time_series"
# Our data names the exchange (operating MIC). The service answers with the market
# segment, for example XNGS for the Nasdaq Global Select Market, and does not find XNAS.
_EXCHANGES = {"XNAS": ("NASDAQ", {"XNAS", "XNGS", "XNMS", "XNCM"}), "XNYS": ("NYSE", {"XNYS"})}
_MAX_ROWS = 5000
_MAX_RESPONSE_BYTES = 8 * 1024**2
_DAILY_CREDITS = 800
_SECONDS_PER_CREDIT = 60 / 8 + 0.5  # 8 credits a minute, with a margin

TERMS = ProviderTerms(
    provider="Twelve Data",
    terms_url="https://support.twelvedata.com/en/articles/18932660-how-you-can-use-the-data",
    checked_on=date(2026, 12, 28),
    automated_access=True,
    local_storage=True,
    redistribution=False,
    commercial_use=False,
    evidence=(
        'Terms 2.2(a): "Access, receive, process, and store Data solely for Internal Use". '
        'Usage article, Basic, for yourself: "Backtesting and research"; '
        '"You can keep what you received during your plan, for internal use".'
    ),
)


class ProviderError(RuntimeError):
    """The service answered with an error or with something unexpected."""


def find_api_key(env_file: Path = REPOSITORY_ROOT / ".env") -> Optional[str]:
    """Return the key from the environment or from ``.env``, without adding it to the environment."""
    if os.environ.get(API_KEY_VARIABLE):
        return os.environ[API_KEY_VARIABLE]
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == API_KEY_VARIABLE:
                return value.strip().strip("\"'") or None
    return None


class TwelveDataProvider:
    """``MarketDataProvider`` that adds prices to tables the user has imported locally."""

    terms = TERMS

    def __init__(
        self,
        reference: LocalDataset,
        *,
        api_key: Optional[str] = None,
        session: Optional[requests.Session] = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        if not set(reference.market.exchanges) <= set(_EXCHANGES):
            raise ValueError("The free Twelve Data plan covers US exchanges only")
        if "daily_prices" in reference.tables:
            raise ValueError("The reference dataset already contains prices")
        if reference.provenance["is_synthetic"].to_pylist().count(True):
            raise ValueError("Real prices cannot be combined with a synthetic reference dataset")
        key = api_key or find_api_key()
        if not key:
            raise ProviderError(f"Set {API_KEY_VARIABLE} in .env or in the environment")
        self.market = reference.market
        self.unavailable: Dict[str, str] = {}  # instrument -> reason, after fetch()
        self._reference = reference
        self._key = key
        self._session = session or requests.Session()
        self._session.trust_env = False  # no proxy or .netrc settings from the environment
        self._sleep = sleep
        self._now = now

    def _request(self, parameters: Mapping[str, str]) -> bytes:
        # The key goes into a header, because URLs end up in logs and error messages.
        response = self._session.get(
            _URL,
            params=dict(parameters),
            headers={"Authorization": f"apikey {self._key}"},
            timeout=30,
            allow_redirects=False,
            stream=True,
        )
        with response:
            content = response.raw.read(_MAX_RESPONSE_BYTES + 1, decode_content=True)
        if len(content) > _MAX_RESPONSE_BYTES:
            raise ProviderError("The response is too large")
        if response.status_code not in (200, 400, 404):
            # 429 means the limit is reached. Stop instead of trying again.
            raise ProviderError(f"Twelve Data answered with HTTP status {response.status_code}")
        return content

    def fetch(self, start: date, end: date) -> Mapping[str, pa.Table]:
        """Return the reference tables plus raw daily prices from ``start`` to ``end``."""
        today = self._now().astimezone(ZoneInfo(self.market.timezone)).date()
        if end >= today:
            raise ValueError("end must be before today; the current day is not final")
        # The free plan serves current listings, so the latest ticker identifies the history.
        listings = {row["instrument_id"]: row for row in self._sorted_listings() if row["kind"] != "index"}
        if len(listings) > _DAILY_CREDITS:
            raise ValueError(f"The free plan allows {_DAILY_CREDITS} instruments a day")
        self.unavailable = {}
        prices: List[Dict[str, Any]] = []
        provenance = self._reference.provenance.to_pylist()
        for number, (instrument_id, listing) in enumerate(listings.items()):
            if number:
                self._sleep(_SECONDS_PER_CREDIT)
            content = self._request(
                {
                    "symbol": listing["symbol"],
                    "exchange": _EXCHANGES[listing["exchange"]][0],
                    "interval": "1day",
                    "start_date": start.isoformat(),
                    "end_date": (end + timedelta(days=1)).isoformat(),
                    "adjust": "none",
                    "order": "ASC",
                    "outputsize": str(_MAX_ROWS),
                }
            )
            rows = self._parse(content, instrument_id, listing)
            digest = hashlib.sha256(content).hexdigest()
            identifier = f"twelve-data-{instrument_id}-{digest[:16]}"
            rows = [{**row, "provenance_id": identifier} for row in rows if start <= row["date"] <= end]
            if rows:
                prices += rows
                provenance.append(
                    {
                        "provenance_id": identifier,
                        "provider": TERMS.provider,
                        "source": f"{_URL} symbol={listing['symbol']} exchange={_EXCHANGES[listing['exchange']][0]} adjust=none",
                        "retrieved_at": self._now(),
                        "content_sha256": digest,
                        "terms_url": TERMS.terms_url,
                        "redistribution_allowed": False,
                        "is_synthetic": False,
                    }
                )
        tables = {name: self._reference.tables.get(name, SCHEMAS[name].empty_table()) for name in IMPORTABLE}
        tables["daily_prices"] = pa.Table.from_pylist(prices, schema=SCHEMAS["daily_prices"])
        tables["provenance"] = pa.Table.from_pylist(provenance, schema=SCHEMAS["provenance"])
        return tables

    def _sorted_listings(self) -> List[Dict[str, Any]]:
        return sorted(self._reference.tables["instruments"].to_pylist(), key=lambda row: row["valid_from"])

    def _parse(self, content: bytes, instrument_id: str, listing: Mapping[str, Any]) -> List[Dict[str, Any]]:
        try:
            answer = json.loads(content, parse_float=Decimal)
        except ValueError as error:
            raise ProviderError("The response is not valid JSON") from error
        if answer.get("status") != "ok":
            code = answer.get("code")
            if code not in (400, 404):
                raise ProviderError(f"Twelve Data error {code}")
            # Typically an unknown or delisted symbol. The quality report will show the missing prices.
            self.unavailable[instrument_id] = f"error {code} for {listing['symbol']}"
            return []
        meta, values = answer["meta"], answer["values"]
        exchange, segments = _EXCHANGES[listing["exchange"]]
        expected = {"symbol": listing["symbol"], "exchange": exchange, "currency": self.market.currency}
        for key, value in expected.items():
            if meta.get(key) != value:
                raise ProviderError(f"Asked for {key} {value}, received {meta.get(key)!r}")
        if meta.get("mic_code") not in segments:
            raise ProviderError(f"Asked for exchange {exchange}, received MIC {meta.get('mic_code')!r}")
        if len(values) >= _MAX_ROWS:
            raise ProviderError(f"More than {_MAX_ROWS} days requested; choose a shorter period")
        try:
            return [
                {
                    "instrument_id": instrument_id,
                    "date": date.fromisoformat(row["datetime"]),
                    **{name: float(row[name]) for name in ("open", "high", "low", "close")},
                    "volume": int(row["volume"]),
                    "turnover": None,
                }
                for row in values
            ]
        except (KeyError, TypeError, ValueError) as error:
            raise ProviderError(f"Unexpected values for {listing['symbol']}: {error!r}") from error
