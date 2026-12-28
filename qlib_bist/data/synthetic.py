"""An invented market for demonstrations, for example in Colab notebooks.

Prices are independent random walks. Nothing in them can be predicted, so a model
that seems to work on them is wrong. Never show results as market performance.
"""

from datetime import date, datetime, timezone

import numpy as np
import pyarrow as pa

from qlib_bist.markets import get_market

from .calendars import bist_calendar
from .schemas import SCHEMAS, MarketData

SOURCE = "synthetic-demo"


def synthetic_market(
    shares: int = 40, start: date = date(2019, 1, 1), end: date = date(2026, 6, 30), *, seed: int = 0
) -> MarketData:
    """Return invented daily prices in the form of BIST data, with the real BIST calendar."""
    market = get_market("BIST")
    calendar = bist_calendar(market, start, end, provenance_id=SOURCE)
    sessions = [row["date"] for row in calendar.to_pylist() if row["session_type"] != "closed"]
    random, prices = np.random.default_rng(seed), []
    codes = [f"SYN{number:03d}" for number in range(shares)]
    for code in codes:
        spread = random.uniform(0.008, 0.022)
        steps = np.clip(random.normal(0.0, spread, (len(sessions), 2)), -0.045, 0.045)
        closes = random.uniform(20, 200) * np.exp(np.cumsum(steps.sum(axis=1)))
        opens = closes * np.exp(-steps[:, 1])
        reach = 1 + np.abs(random.normal(0, 0.002, (len(sessions), 2)))
        volumes = random.lognormal(14, 0.4, len(sessions)).astype("int64")
        for day, opening, close, (up, down), volume in zip(sessions, opens, closes, reach, volumes):
            values = {"open": round(opening, 2), "close": round(close, 2)}
            prices.append(
                {
                    "instrument_id": code,
                    "date": day,
                    **values,
                    "high": round(max(values.values()) * up, 2),
                    "low": round(min(values.values()) / down, 2),
                    "volume": int(volume),
                    "turnover": None,
                    "provenance_id": SOURCE,
                }
            )
    always = {"valid_from": start, "valid_to": None, "provenance_id": SOURCE}
    rows = {
        "instruments": [
            {
                "instrument_id": code,
                "symbol": code,
                "exchange": "XIST",
                "kind": "share",
                "name": f"Synthetic {code}",
                "isin": None,
                **always,
            }
            for code in codes
        ],
        "daily_prices": prices,
        "market_segments": [{"instrument_id": code, "segment": "yildiz", **always} for code in codes],
        "price_limits": [{"segment": "yildiz", "limit_ratio": 0.2, **always}],
        "provenance": [
            {
                "provenance_id": SOURCE,
                "provider": "synthetic",
                "source": "qlib_bist/data/synthetic.py",
                "retrieved_at": datetime(2026, 12, 28, tzinfo=timezone.utc),
                "content_sha256": None,
                "terms_url": None,
                "redistribution_allowed": True,
                "is_synthetic": True,
            }
        ],
    }
    tables = {name: pa.Table.from_pylist(rows.get(name, []), schema=SCHEMAS[name]) for name in SCHEMAS}
    return MarketData(market=market, **{**tables, "trading_calendar": calendar})
