"""Bring authorised prices into the bot: from a folder of the user, or from Twelve Data for the US.

Rows with errors are left out and reported, never corrected. Later changes to
prices or corporate actions of past sessions are reported too, because portfolios
that were already valued with them are not recalculated.
"""

import hashlib
import json
import shutil
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pyarrow as pa
import pyarrow.compute as pc

from qlib_bist.config.paths import RuntimePaths
from qlib_bist.data import (
    MarketData,
    check_quality,
    collect,
    import_dataset,
    load_snapshot,
    read_dataset,
    save_snapshot,
)
from qlib_bist.data.calendars import builtin_calendar
from qlib_bist.data.importer import DESCRIPTION_FILE
from qlib_bist.security import sha256_file

from .clock import MarketClock
from .database import Database
from .market import MIN_COVERAGE, latest_snapshot, register

_KEPT_SNAPSHOTS = 10
_OVERLAP = timedelta(days=20)  # requested again on every update, to notice corrections of the source


class UpdateError(RuntimeError):
    """The data could not be updated. The text is for the user."""


def _name(code: str) -> str:
    return f"kaynak:{code}"


def source_of(db: Database, code: str) -> Optional[Dict[str, str]]:
    """Return where the data of a market come from: ``kind`` (``klasor`` or ``twelve_data``) and ``folder``."""
    text = db.control(_name(code))
    return json.loads(text) if text else None


def without_errors(data: MarketData) -> Tuple[MarketData, List[Dict[str, Any]], pa.Table]:
    """Leave out price rows with errors. Return the rest, the rows left out and the quality report of the rest."""
    report = check_quality(data).to_pylist()
    wrong = [
        row
        for row in report
        if row["severity"] == "error" and row["dataset"] == "daily_prices" and row["subject"] and row["date"]
    ]
    if wrong:
        keys = {(row["subject"], row["date"]) for row in wrong}
        prices = data.daily_prices
        pairs = zip(prices["instrument_id"].to_pylist(), prices["date"].to_pylist())
        data = replace(data, daily_prices=prices.filter(pa.array([pair not in keys for pair in pairs], pa.bool_())))
    return data, wrong, check_quality(data)


def _revisions(old: MarketData, new: MarketData) -> List[str]:
    """Describe changes of sessions that the older data already contained."""
    last = max(old.daily_prices["date"].to_pylist())
    tables = [d.daily_prices.select(["instrument_id", "date", "close"]).to_pandas() for d in (old, new)]
    both = tables[0].merge(tables[1], on=["instrument_id", "date"], suffixes=("_old", "_new"))
    changed = both[both["close_old"] != both["close_new"]]
    found = []
    if len(changed):
        names = ", ".join(sorted(set(changed["instrument_id"]))[:5])
        found.append(f"Geçmiş {len(changed)} kapanış fiyatı kaynakta değişti ({names}).")
    columns = ["instrument_id", "action_type", "ex_date"]
    before, after = (
        {tuple(row.values()) for row in d.corporate_actions.select(columns).to_pylist()} for d in (old, new)
    )
    late = sorted(row for row in after - before if row[2] <= last)
    if late:
        names = ", ".join(f"{code} {day}" for code, _, day in late[:5])
        found.append(f"Geçmişe ait {len(late)} kurumsal işlem sonradan eklendi ({names}).")
    return found


def store(db: Database, data: MarketData, name: str, now: datetime, *, snapshots: Path, synthetic: bool) -> str:
    """Check the data, save them as a snapshot, register it and return a summary in Turkish."""
    code = data.market.code
    if data.is_synthetic != synthetic:
        kind = "sentetik" if data.is_synthetic else "gerçek"
        raise UpdateError(f"Bu veritabanı {kind} veri kabul etmez; sentetik ve gerçek veri ayrı tutulur.")
    data, wrong, report = without_errors(data)
    if not data.daily_prices.num_rows:
        raise UpdateError("Veri setinde kullanılabilir fiyat yok.")
    errors = [row for row in report.to_pylist() if row["severity"] == "error"]
    if errors:
        kinds = ", ".join(sorted({row["check"] for row in errors}))
        raise UpdateError(f"Veri seti {len(errors)} hata nedeniyle kabul edilmedi ({kinds}).")
    previous = latest_snapshot(db, code)
    notes = []
    if previous is not None and (snapshots / previous["name"]).is_dir():
        notes = _revisions(load_snapshot(snapshots, previous["name"]), data)
    if not (snapshots / name).exists():
        save_snapshot(data, snapshots, name)
    kinds = sorted({row["check"] for row in report.to_pylist()})
    last = max(data.daily_prices["date"].to_pylist())
    with db.transaction():
        register(db, name, data, kinds, now, snapshots=snapshots)
        for row in wrong:
            text = f"{row['subject']} {row['date']} satırı dışarıda bırakıldı: {row['check']}"
            db.data_event(now, code, row["date"], "HATALI_SATIR", text, row["subject"])
        for number, text in enumerate(notes):
            db.data_event(now, code, last, "GECMIS_DEGISTI", text, str(number))
    left_out = f", {len(wrong)} hatalı satır dışarıda" if wrong else ""
    return f"{code}: {len(data.instruments)} hisse, son seans {last}{left_out}."


def folder_digest(folder: Path) -> str:
    """Return a digest that changes with any file of a data set folder."""
    files = sorted(path for path in folder.iterdir() if path.is_file())
    return hashlib.sha256("".join(f"{path.name}:{sha256_file(path)};" for path in files).encode()).hexdigest()


def _content_digest(data: MarketData) -> str:
    """Return a digest of the prices and corporate actions."""
    digest = hashlib.sha256()
    for table in (data.daily_prices.drop_columns("provenance_id"), data.corporate_actions, data.instruments):
        digest.update(table.to_pandas().to_csv(index=False).encode("utf-8"))
    return digest.hexdigest()


def add_source(db: Database, folder: Path, now: datetime) -> str:
    """Remember a data set folder as the source of its market and return the code of the market."""
    folder = Path(folder).resolve()
    if not (folder / DESCRIPTION_FILE).is_file():
        raise UpdateError(f"{folder} içinde {DESCRIPTION_FILE} yok.")
    dataset = read_dataset(folder)
    kind = "klasor" if "daily_prices" in dataset.tables else "twelve_data"
    if kind == "twelve_data" and dataset.market.code != "US":
        raise UpdateError(
            f"{dataset.market.code} klasöründe daily_prices dosyası yok. Bu pazar için otomatik indirme izni "
            "bulunmuyor; izinli fiyat dosyasını klasöre ekleyin."
        )
    with db.transaction():
        db.set_control(_name(dataset.market.code), json.dumps({"kind": kind, "folder": str(folder)}))
        db.audit(now, "kullanıcı", "veri kaynağı", {"market": dataset.market.code, "kind": kind})
    return dataset.market.code


def update(
    db: Database, clock: MarketClock, now: datetime, paths: RuntimePaths, *, provider: Optional[Any] = None
) -> str:
    """Get the newest permitted data of a market. ``provider`` replaces Twelve Data in tests."""
    code = clock.market.code
    source = source_of(db, code)
    if source is None:
        raise UpdateError(f"{code}: izinli veri kaynağı tanımlı değil.")
    folder, session = Path(source["folder"]), clock.latest_ready(now)
    if not folder.is_dir():
        raise UpdateError(f"{code}: veri klasörü bulunamadı ({folder}).")
    if source["kind"] == "klasor":
        digest = folder_digest(folder)
        if db.control(f"parmak:{code}") == digest:
            return f"{code}: klasörde yeni dosya yok."
        data = import_dataset(folder)
        if data.market.code != code:
            raise UpdateError(f"Klasör artık {data.market.code} verisi içeriyor; {code} için kullanılamaz.")
        last = max(data.daily_prices["date"].to_pylist(), default=session)
        summary = store(
            db,
            data,
            f"paper-{code.lower()}-{last:%Y%m%d}-{digest[:8]}",
            now,
            snapshots=paths.snapshots,
            synthetic=False,
        )
        db.set_control(f"parmak:{code}", digest)
    else:
        summary = _twelve_data(db, clock, now, folder, session, paths, provider)
    _prune(db, code, paths.snapshots)
    return summary


def _twelve_data(
    db: Database, clock: MarketClock, now: datetime, folder: Path, session: date, paths: RuntimePaths, provider: Any
) -> str:
    code, entry = clock.market.code, latest_snapshot(db, clock.market.code)
    reference_digest = folder_digest(folder)
    old = None if entry is None else load_snapshot(paths.snapshots, entry["name"])
    if old is not None and entry and entry["last_session"] >= str(session):
        days = Counter(old.daily_prices["date"].to_pylist())
        full = days[session] >= MIN_COVERAGE * max(days[day] for day in sorted(days)[-6:])
        if full and db.control(f"parmak:{code}") == reference_digest:
            return f"{code}: veri zaten güncel ({entry['last_session']})."
    reference = read_dataset(folder)
    calendar = reference.tables["trading_calendar"]
    begin = min(row["date"] for row in calendar.to_pylist() if row["session_type"] != "closed")
    extended, _ = builtin_calendar(clock.market, begin, session, provenance_id=calendar["provenance_id"][0].as_py())
    known = set() if old is None else set(old.daily_prices["instrument_id"].to_pylist())
    listed = set(reference.tables["instruments"]["instrument_id"].to_pylist())
    if old is None or not listed <= known:
        old, start, cache = None, begin, paths.responses
    else:
        start = max(begin, date.fromisoformat(entry["last_session"]) - _OVERLAP) if entry else begin
        cache = paths.paper / "onbellek"
    reference = replace(
        reference,
        tables={**reference.tables, "trading_calendar": extended},
        excluded_prices={key: why for key, why in reference.excluded_prices.items() if start <= key[1] <= session},
    )
    if provider is None:
        from qlib_bist.data.twelve_data import TwelveDataProvider

        provider = TwelveDataProvider
    service = provider(reference, cache=cache)
    data = collect(service, start, session)
    if old is not None:
        data = _joined(old, data, start)
    summary = store(
        db,
        data,
        f"paper-{code.lower()}-{session:%Y%m%d}-{_content_digest(data)[:8]}",
        now,
        snapshots=paths.snapshots,
        synthetic=False,
    )
    with db.transaction():
        for instrument, reason in service.unavailable.items():
            db.data_event(now, code, session, "FIYAT_YOK", f"{instrument}: kaynak fiyat vermedi ({reason})", instrument)
        db.set_control(f"parmak:{code}", reference_digest)
    if cache != paths.responses and cache.is_dir():
        shutil.rmtree(cache)  # the answers are in the snapshot now
    return summary


def _joined(old: MarketData, new: MarketData, start: date) -> MarketData:
    """Return the new data preceded by the older prices."""
    earlier = old.daily_prices.filter(pc.less(old.daily_prices["date"], pa.scalar(start, pa.date32())))
    prices = pa.concat_tables([earlier, new.daily_prices])
    used = set(earlier["provenance_id"].to_pylist())
    present = set(new.provenance["provenance_id"].to_pylist())
    keep = [name in used and name not in present for name in old.provenance["provenance_id"].to_pylist()]
    provenance = pa.concat_tables([old.provenance.filter(pa.array(keep, pa.bool_())), new.provenance])
    return replace(new, daily_prices=prices, provenance=provenance)


def _prune(db: Database, code: str, snapshots: Path) -> None:
    """Delete old snapshots of the bot. The newest one contains all prices of the older ones."""
    rows = db.rows("SELECT name FROM snapshots WHERE market = ? ORDER BY id DESC", [code])
    for row in rows[_KEPT_SNAPSHOTS:]:
        path = snapshots / row["name"]
        if row["name"].startswith(f"paper-{code.lower()}-") and path.is_dir():
            shutil.rmtree(path)
