"""Conversion of a snapshot into Qlib's binary format.

Prices are adjusted forwards: the factor of every instrument starts at 1 and
changes on each ex-date. Adding later data therefore never changes earlier
values, so today's file contains no trace of future splits or dividends. Only
price ratios are meaningful in either direction; the traded price is always
``$close / $factor``.
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

import numpy as np
import pandas as pd

from qlib_bist.security import sha256_file
from qlib_bist.security.paths import PathLike

from .quality import check_quality, connect, require_no_errors
from .schemas import MarketData
from .store import load_snapshot, new_directory, snapshot_path

EXPORT_VERSION = 1
MANIFEST = "qlib_bist.json"
SYNTHETIC_LABEL = "SYNTHETIC DATA, not market data"
_CODE = re.compile(r"[A-Z0-9](?:[A-Z0-9._-]*[A-Z0-9])?")
_RESERVED_LISTS = {"all", "indices"}


class ExportError(ValueError):
    """The data cannot be converted without guessing."""


def adjustment_factors(prices: pd.Series, actions: pd.DataFrame) -> pd.Series:
    """Return the cumulative forward adjustment factor for raw closing ``prices``.

    ``prices`` is indexed by date in ascending order. On each ex-date the
    theoretical price after the event is

        (close before - dividends + subscription price * new shares) / shares after

    with all amounts per share held before the event. This is the method Borsa
    Istanbul uses for its reference prices. A split is a change in the number of
    shares without payment.
    """
    factors = pd.Series(1.0, index=prices.index)
    for ex_date, events in actions.sort_values(["ex_date", "action_id"]).groupby("ex_date"):
        before = prices.index < ex_date
        if not before.any() or before.all():
            continue  # Outside the price history; nothing to connect.
        shares, cash = 1.0, 0.0
        for event in events.itertuples():
            if event.action_type in ("split", "bonus_issue", "rights_issue"):
                shares += event.share_ratio - 1
                if event.action_type == "rights_issue":
                    cash += event.subscription_price * (event.share_ratio - 1)
            elif event.action_type == "cash_dividend":
                cash -= event.cash_per_share
            else:
                raise ExportError(f"{event.action_id}: {event.action_type} cannot be adjusted automatically")
        # An earlier ex-date in the same gap has already changed the reference price.
        last = prices[before].iloc[-1] * factors[before].iloc[-1] / factors[~before].iloc[0]
        reference = (last + cash) / shares
        if not reference > 0:
            raise ExportError(f"Corporate actions on {ex_date} give a reference price of {reference}")
        factors[~before] *= last / reference
    return factors


def instrument_frame(raw: pd.DataFrame, actions: pd.DataFrame, sessions: pd.Index) -> pd.DataFrame:
    """Return adjusted prices and other Qlib fields for one instrument, aligned to every session from its first to its last price."""
    raw = raw.set_index("date").sort_index()
    factor = adjustment_factors(raw["close"], actions)
    fields = pd.DataFrame({name: raw[name] * factor for name in ("open", "high", "low", "close")})
    fields["volume"] = raw["volume"] / factor
    fields["vwap"] = (raw["turnover"] / raw["volume"].where(raw["volume"] > 0)) * factor
    fields["factor"] = factor
    fields["change"] = fields["close"] / fields["close"].shift(1) - 1
    if "limit" in raw:
        fields["limit"] = raw["limit"]
    span = sessions[(sessions >= raw.index[0]) & (sessions <= raw.index[-1])]
    return fields.reindex(span)  # Sessions without a price stay empty; Qlib treats them as suspended.


def _spans(intervals: pd.DataFrame, sessions: pd.Index) -> List[Tuple[str, str, str]]:
    """Convert half-open validity intervals into Qlib's closed session intervals."""
    lines = []
    for row in intervals.itertuples():
        inside = sessions[sessions >= row.valid_from]
        if not pd.isna(row.valid_to):
            inside = inside[inside < row.valid_to]
        if len(inside):
            lines.append((row.instrument_id, str(inside[0]), str(inside[-1])))
    return sorted(lines)


def _write_lines(path: Path, lines: List[str]) -> None:
    path.parent.mkdir(exist_ok=True)
    path.write_bytes("".join(line + "\n" for line in lines).encode("utf-8"))  # same bytes on every platform


def _write_qlib_files(data: MarketData, target: Path) -> Dict[str, Any]:
    from qlib.utils import code_to_fname  # deferred: importing Qlib is slow

    with connect(data) as database:
        sessions = pd.Index(
            [
                row[0]
                for row in database.execute(
                    "SELECT date FROM trading_calendar WHERE session_type <> 'closed' ORDER BY date"
                ).fetchall()
            ]
        )
        # One row per price, with the daily price limit that applied, if any.
        rows = database.sql("""SELECT p.*, l.limit_ratio AS "limit" FROM daily_prices p
            LEFT JOIN market_segments s ON s.instrument_id = p.instrument_id
                AND p.date >= s.valid_from AND (s.valid_to IS NULL OR p.date < s.valid_to)
            LEFT JOIN price_limits l ON l.segment = s.segment
                AND p.date >= l.valid_from AND (l.valid_to IS NULL OR p.date < l.valid_to)
            ORDER BY p.instrument_id, p.date""").to_arrow_table()
    prices = rows.to_pandas(date_as_object=True)
    if not data.market.has_price_limits:
        prices = prices.drop(columns="limit")
    instruments = data.instruments.to_pandas(date_as_object=True)
    actions = data.corporate_actions.to_pandas(date_as_object=True)
    position = {day: index for index, day in enumerate(sessions)}

    for code in instruments["instrument_id"].unique():
        if not _CODE.fullmatch(code):
            raise ExportError(f"Instrument {code!r}: use capital letters, digits, '.', '_' and '-' only")
    _write_lines(target / "calendars" / "day.txt", [str(day) for day in sessions])
    for code, raw in prices.groupby("instrument_id", sort=True):
        fields = instrument_frame(raw, actions[actions["instrument_id"] == code], sessions)
        directory = target / "features" / code_to_fname(code).lower()
        directory.mkdir(parents=True)
        for name, values in fields.items():
            content = np.concatenate(([position[fields.index[0]]], values.to_numpy(dtype="float64")))
            content.astype("<f4").tofile(directory / f"{name}.day.bin")

    lists = {
        "all": instruments[instruments["kind"] != "index"],
        "indices": instruments[instruments["kind"] == "index"],
    }
    for index_code, members in data.index_membership.to_pandas(date_as_object=True).groupby("index_code"):
        name = index_code.lower()
        if name in _RESERVED_LISTS or not _CODE.fullmatch(index_code):
            raise ExportError(f"Index code {index_code!r} cannot be used as a file name")
        lists[name] = members
    for name, intervals in lists.items():
        lines = ["\t".join(line) for line in _spans(_merge_adjacent(intervals), sessions)]
        if lines or name == "all":
            _write_lines(target / "instruments" / f"{name}.txt", lines)
    return {
        code: [
            {"symbol": row.symbol, "exchange": row.exchange, "from": str(row.valid_from)}
            for row in group.sort_values("valid_from").itertuples()
        ]
        for code, group in instruments.groupby("instrument_id", sort=True)
    }


def _merge_adjacent(intervals: pd.DataFrame) -> pd.DataFrame:
    """Join periods that touch, such as the two sides of a ticker change."""
    merged: List[Dict[str, Any]] = []
    for row in intervals.sort_values(["instrument_id", "valid_from"]).itertuples():
        if merged and merged[-1]["instrument_id"] == row.instrument_id and merged[-1]["valid_to"] == row.valid_from:
            merged[-1]["valid_to"] = row.valid_to
        else:
            merged.append({"instrument_id": row.instrument_id, "valid_from": row.valid_from, "valid_to": row.valid_to})
    return pd.DataFrame(merged, columns=["instrument_id", "valid_from", "valid_to"])


def export_qlib(snapshots: PathLike, name: str, root: PathLike) -> Path:
    """Convert snapshot ``name`` into a new Qlib data directory below ``root`` and return its path."""
    data = load_snapshot(snapshots, name)
    require_no_errors(check_quality(data))
    with new_directory(root, name) as temporary:
        symbols = _write_qlib_files(data, temporary)
        files = {
            path.relative_to(temporary).as_posix(): sha256_file(path)
            for path in sorted(temporary.rglob("*"))
            if path.is_file()
        }
        manifest = {
            "export_version": EXPORT_VERSION,
            "market": data.market.code,
            "currency": data.market.currency,
            "is_synthetic": data.is_synthetic,
            "label": SYNTHETIC_LABEL if data.is_synthetic else f"{data.market.code} market data",
            "snapshot": {
                "name": name,
                "manifest_sha256": sha256_file(snapshot_path(snapshots, name) / "manifest.json"),
            },
            "adjustment": "forward; factor starts at 1; splits, rights and gross cash dividends",
            "symbols": symbols,
            "sha256": files,
        }
        (temporary / MANIFEST).write_bytes(json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8"))
    return snapshot_path(root, name)


def verify_export(directory: PathLike) -> Mapping[str, Any]:
    """Check that a Qlib data directory is complete and unmodified, and return its manifest."""
    root = Path(directory).resolve()
    path = root / MANIFEST
    if not path.is_file():
        raise ExportError(f"{root} was not written by export_qlib; other Qlib data is not accepted")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("export_version") != EXPORT_VERSION:
        raise ExportError(f"Unsupported export version in {path}; export the snapshot again")
    present = {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file() and p != path}
    if set(present) != set(manifest["sha256"]):
        raise ExportError(f"Files were added to or removed from {root}")
    for relative, digest in manifest["sha256"].items():
        if sha256_file(present[relative]) != digest:
            raise ExportError(f"SHA-256 mismatch for {present[relative]}; the export was modified")
    return manifest
