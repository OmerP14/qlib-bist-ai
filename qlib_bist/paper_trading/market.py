"""What the bot knows about one market: registered data up to the last finished session, and its problems.

Prices come only from data sets of the same market. If there is none, the state is
``DATA_UNAVAILABLE``; another market is never used instead.
"""

import csv
import json
import math
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from functools import cached_property
from pathlib import Path
from typing import Dict, FrozenSet, List, Mapping, Optional

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from qlib_bist.backtesting import MarketHistory, market_history
from qlib_bist.data import MarketData, load_snapshot, members_on
from qlib_bist.fundamentals import compute_metrics, read_facts
from qlib_bist.models.panel import compact_panel
from qlib_bist.risk import MarketView, market_view
from qlib_bist.security import sha256_file

from .clock import MarketClock
from .database import Database, stamp

DATA_UNAVAILABLE = "DATA_UNAVAILABLE"
# Instrument that the portfolios are compared with, if the data contain it.
BENCHMARKS: Mapping[str, str] = {"BIST": "XU100", "US": "SPY"}
MIN_COVERAGE = 0.9  # of the shares with a price in the session before; below it, the data are not complete yet
_JUMP_MARGIN = 0.005
_WINDOW = 700  # sessions kept for calculations; indicators need 252


class DataUnavailable(RuntimeError):
    """There are no permitted prices for the market."""


def until(data: MarketData, last: date, first: Optional[date] = None) -> MarketData:
    """Return the data as if it had been collected after ``last``; optionally without the time before ``first``."""

    def cut(table: pa.Table, column: str, lower: bool = True) -> pa.Table:
        keep = pc.less_equal(table[column], pa.scalar(last, pa.date32()))
        if lower and first is not None:
            keep = pc.and_(keep, pc.greater_equal(table[column], pa.scalar(first, pa.date32())))
        return table.filter(keep)

    return replace(
        data,
        daily_prices=cut(data.daily_prices, "date"),
        trading_calendar=cut(data.trading_calendar, "date"),
        corporate_actions=cut(data.corporate_actions, "ex_date"),
        index_membership=cut(data.index_membership, "valid_from", lower=False),
    )


def read_sectors(path: Path) -> Dict[str, str]:
    """Read ``instrument_id,sector`` rows. A missing file means that no sector is known."""
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if rows and set(rows[0]) != {"instrument_id", "sector"}:
        raise ValueError(f"{path.name}: sütunlar instrument_id,sector olmalı")
    return {row["instrument_id"].strip(): row["sector"].strip() for row in rows if (row["sector"] or "").strip()}


def confirmation(market: str, session: date, instrument: str = "") -> str:
    """Return the name under which a person's confirmation of unusual data is stored."""
    return f"onay:{market}:{session}:{instrument}"


@dataclass(frozen=True)
class MarketContext:
    """Prices up to the last finished session, with everything derived from them."""

    clock: MarketClock
    snapshot: str
    data: MarketData  # complete history up to the last finished session, for training
    history: MarketHistory  # the most recent part
    sectors: Mapping[str, str]
    confirmed: FrozenSet[str] = frozenset()
    facts: Optional[pa.Table] = None
    views: Dict[date, MarketView] = field(default_factory=dict, compare=False)

    @property
    def code(self) -> str:
        return self.clock.market.code

    @cached_property
    def last_session(self) -> date:
        """The last session with any price."""
        known = self.history.close.notna().any(axis=1)
        return known[known].index[-1]

    @cached_property
    def recent(self) -> MarketData:
        return until(self.data, self.history.close.index[-1], self.history.close.index[0])

    @cached_property
    def shares(self) -> FrozenSet[str]:
        table = self.data.instruments.to_pandas()
        return frozenset(table.loc[table["kind"] == "share", "instrument_id"]) & frozenset(self.history.close.columns)

    @cached_property
    def panel(self) -> pd.DataFrame:
        """Model inputs of the recent sessions."""
        return compact_panel(self.recent, ())

    def view(self, session: date) -> MarketView:
        if session not in self.views:
            self.views[session] = market_view(self.history, session, self.sectors)
        return self.views[session]

    def incomplete(self, session: date) -> Optional[str]:
        """Return why the prices of a session cannot be used yet, or ``None``."""
        if session not in self.history.close.index:
            return f"{session} seansı veri setinde yok."
        position = self.history.close.index.get_loc(session)
        now = self.history.close.iloc[position].notna()
        before = self.history.close.iloc[max(0, position - 1)].notna()
        expected = [code for code in self.shares if before[code]]
        found = sum(bool(now[code]) for code in expected)
        if now.any() and (not expected or found >= MIN_COVERAGE * len(expected)):
            return None
        if confirmation(self.code, session) in self.confirmed:
            return None
        return f"{session} için {len(expected)} hisseden yalnızca {found} tanesinin fiyatı var."

    @cached_property
    def _moves(self) -> pd.DataFrame:
        h = self.history
        previous = (h.close * h.share_ratio.cumprod()).ffill().shift(1) / h.share_ratio.cumprod()
        return (h.close + h.cash / h.share_ratio) / previous - 1

    def jump(self, instrument: str, session: date) -> Optional[str]:
        """Return a description of a price move that needs a person to look at it, or ``None``."""
        move = self._moves.at[session, instrument] if instrument in self._moves.columns else math.nan
        limit = self.clock.market.review_move
        if self.history.limit is not None and np.isfinite(self.history.limit.at[session, instrument]):
            limit = float(self.history.limit.at[session, instrument])
        if not np.isfinite(move) or abs(move) <= limit + _JUMP_MARGIN:
            return None
        if confirmation(self.code, session, instrument) in self.confirmed:
            return None
        change = f"%{move * 100:+.1f}".replace(".", ",")
        return (
            f"{instrument} {session} günü {change} değişti; kayıtlı bir bölünme veya bedelsiz yok. "
            "Eksik kurumsal işlemi ekleyin ya da değişim gerçekse veriyi onaylayın."
        )

    def jumps_since(self, first: date, session: date) -> Dict[str, str]:
        """Return shares with unconfirmed moves. Their indicators cannot be trusted."""
        days = [day for day in self.history.close.index if first <= day <= session]
        found = {}
        for code in self._moves.columns:
            for day in days:
                text = self.jump(code, day)
                if text:
                    found[code] = text
        return found

    def universe(self, session: date) -> List[str]:
        """Return the shares that may be bought: index members of that day if known, otherwise all shares."""
        row = self.history.close.loc[session]
        members = members_on(self.data, self.clock.market.benchmark, session) or self.shares
        return sorted(code for code in members & self.shares if np.isfinite(row[code]))

    @cached_property
    def labels(self) -> List[str]:
        """Texts that must accompany every result."""
        found = []
        if self.data.is_synthetic:
            found.append("SENTETİK VERİ: fiyatlar uydurmadır; sonuçlar hiçbir piyasayı yansıtmaz.")
        if not self.data.index_membership.num_rows:
            found.append(
                "SEÇİM YANLILIĞI: tarihsel endeks üyeliği yok; hisse listesi bugünden geriye bakılarak seçilmiş olabilir."
            )
        kinds = set(self.data.corporate_actions["action_type"].to_pylist())
        if not kinds:
            found.append("EKSİK KURUMSAL İŞLEM VERİSİ: bölünme, bedelsiz ve temettü kaydı yok.")
        elif "cash_dividend" not in kinds:
            found.append("EKSİK TEMETTÜ VERİSİ: getiriler temettü içermez.")
        if self.benchmark_code is None:
            found.append("KARŞILAŞTIRMA ENDEKSİ YOK: veri setinde endeks fiyatı bulunmuyor.")
        return found

    @property
    def benchmark_code(self) -> Optional[str]:
        code = BENCHMARKS.get(self.code)
        return code if code in self.history.close.columns else None

    def benchmark(self, session: date) -> Optional[float]:
        """Return the adjusted close of the benchmark, or ``None``."""
        if self.benchmark_code is None:
            return None
        h = self.history
        value = float((h.close * h.share_ratio.cumprod()).at[session, self.benchmark_code])
        return value if np.isfinite(value) else None

    def fundamentals(self, instrument: str, moment: datetime) -> Dict[str, float]:
        """Return a few key figures that were public at ``moment``. What is unknown is left out."""
        if self.facts is None:
            return {}
        metrics = compute_metrics(self.facts, instrument, moment)
        names = ("net_income", "net_margin", "return_on_equity", "debt_to_equity")
        return {n: metrics[n].value for n in names if n in metrics and metrics[n].value is not None}


def build_context(
    clock: MarketClock,
    snapshot: str,
    data: MarketData,
    now: datetime,
    *,
    sectors: Mapping[str, str],
    confirmed: FrozenSet[str] = frozenset(),
    facts: Optional[pa.Table] = None,
) -> MarketContext:
    """Cut the data at the last session that is finished at ``now`` and prepare it."""
    if data.market.code != clock.market.code:
        raise ValueError(f"{clock.market.code} için {data.market.code} verisi kullanılamaz")
    data = until(data, clock.latest_ready(now))
    if not data.daily_prices.num_rows:
        raise DataUnavailable(f"{clock.market.code}: tamamlanmış seans verisi yok")
    if facts is not None and pc.any(facts["is_synthetic"]).as_py() and not data.is_synthetic:
        raise ValueError("Sentetik bilanço verisi gerçek fiyatlarla birlikte kullanılamaz")
    calendar = data.trading_calendar.to_pandas()
    sessions = sorted(calendar.loc[calendar["session_type"] != "closed", "date"])
    history = market_history(until(data, sessions[-1], sessions[-_WINDOW:][0]))
    return MarketContext(clock, snapshot, data, history, sectors, confirmed, facts)


def latest_snapshot(db: Database, market: str) -> Optional[Dict]:
    return db.one("SELECT * FROM snapshots WHERE market = ? ORDER BY id DESC LIMIT 1", [market])


def load_context(db: Database, clock: MarketClock, now: datetime, *, snapshots: Path, folder: Path) -> MarketContext:
    """Load the newest registered data of the market. Every file is compared with its recorded digest."""
    code = clock.market.code
    entry = latest_snapshot(db, code)
    if entry is None:
        raise DataUnavailable(f"{code}: izinli fiyat verisi kayıtlı değil")
    manifest = snapshots / entry["name"] / "manifest.json"
    if not manifest.is_file() or sha256_file(manifest) != entry["sha256"]:
        raise ValueError(f"{entry['name']} veri seti değişmiş veya silinmiş")
    confirmed = frozenset(row["name"] for row in db.rows("SELECT name FROM control WHERE name LIKE 'onay:%'"))
    facts = next((p for p in (folder / f"bilanco-{code}{s}" for s in (".parquet", ".csv")) if p.is_file()), None)
    return build_context(
        clock,
        entry["name"],
        load_snapshot(snapshots, entry["name"]),
        now,
        sectors=read_sectors(folder / f"sektorler-{code}.csv"),
        confirmed=confirmed,
        facts=read_facts(facts) if facts else None,
    )


def register(db: Database, name: str, data: MarketData, warnings: List[str], now: datetime, *, snapshots: Path) -> None:
    """Make a saved snapshot the current data of its market."""
    last = max(data.daily_prices["date"].to_pylist())
    values = dict(market=data.market.code, name=name, sha256=sha256_file(snapshots / name / "manifest.json"))
    values.update(is_synthetic=int(data.is_synthetic), last_session=str(last))
    db.run("DELETE FROM snapshots WHERE market = ? AND name = ?", [data.market.code, name])
    db.add("snapshots", **values, warnings=json.dumps(warnings, ensure_ascii=False), registered_at=stamp(now))
    db.audit(now, "bot", "veri kaydı", {"market": data.market.code, "name": name, "last": str(last)})
