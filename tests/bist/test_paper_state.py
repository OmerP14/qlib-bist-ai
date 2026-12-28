"""Paper trading: database, clock, data updates, scheduler, reports and command line."""

import io
import json
import re
import shutil
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests

from qlib_bist.config.paths import REPOSITORY_ROOT, RuntimePaths
from qlib_bist.data.synthetic import synthetic_market
from qlib_bist.data.twelve_data import TERMS, ProviderError, TwelveDataProvider
from qlib_bist.paper_trading import database, monitoring, scheduler
from qlib_bist.paper_trading.__main__ import PHRASE, main
from qlib_bist.paper_trading.clock import CalendarError
from qlib_bist.paper_trading.database import Database, DatabaseError, restore
from qlib_bist.paper_trading.engine import active_portfolios, market_clock
from qlib_bist.paper_trading.scheduler import AlreadyRunning, Runner, exclusive, recover
from qlib_bist.paper_trading.settings import load_settings
from qlib_bist.paper_trading.updates import UpdateError, add_source, store, update

BIST, US = market_clock("BIST"), market_clock("US")
ISTANBUL, NEW_YORK = ZoneInfo("Europe/Istanbul"), ZoneInfo("America/New_York")
NOW = datetime(2026, 6, 30, 20, 0, tzinfo=ISTANBUL)


# Clock


def test_time_zones_and_daylight_saving():
    winter, summer = US.session(date(2026, 1, 5)), US.session(date(2026, 7, 6))
    assert winter.opens.astimezone(ISTANBUL).time() == time(17, 30)
    assert summer.opens.astimezone(ISTANBUL).time() == time(16, 30)
    # The US changes its clocks on 8 March 2026, Europe on the 29th and Turkey never.
    assert US.session(date(2026, 3, 9)).opens - US.session(date(2026, 3, 6)).opens == timedelta(days=3, hours=-1)
    assert US.ready_at(date(2026, 3, 6)).astimezone(ISTANBUL).time() == time(8, 30)
    assert US.ready_at(date(2026, 3, 9)).astimezone(ISTANBUL).time() == time(7, 30)
    assert BIST.session(date(2026, 3, 30)).opens.astimezone(ISTANBUL).time() == time(10, 0)


def test_sessions_and_status():
    assert BIST.latest_ready(datetime(2026, 6, 30, 19, 29, tzinfo=ISTANBUL)) == date(2026, 6, 29)
    assert BIST.latest_ready(datetime(2026, 6, 30, 19, 30, tzinfo=ISTANBUL)) == date(2026, 6, 30)
    assert US.latest_ready(datetime(2026, 7, 1, 0, 29, tzinfo=NEW_YORK)) == date(2026, 6, 29)
    assert BIST.after(date(2026, 4, 22)) == date(2026, 4, 24)  # 23 April is a holiday
    assert BIST.ends_week(date(2026, 4, 24)) and not BIST.ends_week(date(2026, 4, 22))
    assert "tatil" in BIST.status(datetime(2026, 4, 23, 12, tzinfo=ISTANBUL))
    assert BIST.status(datetime(2026, 10, 28, 12, tzinfo=ISTANBUL)) == "açık (yarım gün)"
    assert BIST.status(datetime(2026, 10, 28, 13, tzinfo=ISTANBUL)) == "kapandı (yarım gün)"


def test_dates_outside_the_official_calendar_are_errors():
    with pytest.raises(CalendarError, match="güncellenmeli"):
        BIST.latest_ready(datetime(2028, 1, 5, tzinfo=ISTANBUL))
    with pytest.raises(CalendarError):
        BIST.after(BIST.sessions[-1].day)
    with pytest.raises(CalendarError):
        BIST.session(date(2026, 4, 23))


# Database


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "paper.db") as opened:
        yield opened


def test_foreign_newer_and_damaged_files_are_refused(tmp_path):
    foreign = tmp_path / "foreign.db"
    with sqlite3.connect(foreign) as connection:
        connection.execute("CREATE TABLE something (x)")
    connection.close()
    newer = tmp_path / "newer.db"
    with Database(newer) as opened:
        opened._connection.execute("PRAGMA user_version = 99")
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"not a database" * 100)
    for path in (foreign, newer, broken):
        with pytest.raises(DatabaseError):
            Database(path)
    with pytest.raises(DatabaseError, match="bulunamadı"):
        Database(tmp_path / "missing.db", create=False)


def test_migration_keeps_a_copy_and_is_all_or_nothing(tmp_path, monkeypatch):
    path = tmp_path / "paper.db"
    first = database.MIGRATIONS[0]
    monkeypatch.setattr(database, "MIGRATIONS", [first])
    with Database(path) as opened:
        opened.set_control("x", "1")
    monkeypatch.setattr(database, "MIGRATIONS", [first, "CREATE TABLE extra (y); CREATE TABLE audit (z);"])
    with pytest.raises(DatabaseError):
        Database(path)
    (tmp_path / "paper-surum1-yedek.db").unlink()
    monkeypatch.setattr(database, "MIGRATIONS", [first])
    with Database(path) as opened:  # still version 1, without the first half of the failed script
        assert not opened.rows("SELECT 1 FROM sqlite_master WHERE name = 'extra'")
    monkeypatch.setattr(database, "MIGRATIONS", [first, "ALTER TABLE halts ADD COLUMN extra TEXT;"])
    with Database(path) as opened:
        assert opened.control("x") == "1" and opened._scalar("PRAGMA user_version") == 2
    assert (tmp_path / "paper-surum1-yedek.db").is_file()


def test_restore_keeps_the_current_file_and_an_active_halt(tmp_path, db):
    db.set_control("x", "old")
    copy = db.backup(tmp_path / "copy.db")
    with pytest.raises(FileExistsError):
        db.backup(copy)
    db.set_control("x", "new")
    db.add("halts", scope="HEPSI", reason="r", since="2026-01-01")
    db.close()
    kept = restore(copy, tmp_path / "paper.db", NOW)
    with Database(tmp_path / "paper.db") as current, Database(kept) as before:
        assert (current.control("x"), before.control("x")) == ("old", "new")
        assert len(current.rows("SELECT * FROM halts")) == 1
    bad = tmp_path / "bad.db"
    bad.write_bytes(copy.read_bytes()[:5000])
    with pytest.raises(DatabaseError):
        restore(bad, tmp_path / "paper.db", NOW)
    with Database(tmp_path / "paper.db") as current:
        assert current.control("x") == "old"


# Settings


def test_settings(tmp_path):
    assert list(load_settings(tmp_path)) == ["BIST", "US"]
    assert load_settings(tmp_path)["BIST"].costs.currency == "TRY"
    path = tmp_path / "ayarlar.toml"
    path.write_text("[US]\nbaslangic_sermayesi = 5000\n[US.risk]\nazami_hisse = 0.05\n", encoding="utf-8")
    settings = load_settings(tmp_path)
    assert (settings["US"].costs.capital, settings["US"].risk.max_position) == (5000, 0.05)
    assert settings["BIST"].costs.capital == 100_000
    for text in ("[XX]", "[US]\nkomisyn = 1", "[US.risk]\nazami = 1", "[US]\nkomisyon = '1'", "[US]\nkomisyon = 2.0"):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            load_settings(tmp_path)


# Data


@pytest.fixture(scope="module")
def prices():
    return synthetic_market(12, start=date(2025, 1, 2))


def write_folder(folder, data, *, last, market="BIST", synthetic=False):
    """Write invented prices as if a user had received them, to test the way of real data."""
    folder.mkdir(exist_ok=True)
    for name in ("instruments", "daily_prices", "market_segments", "price_limits"):
        table = getattr(data, name).to_pandas().drop(columns="provenance_id")
        if name == "daily_prices":
            table = table[table["date"] <= last]
        table.to_csv(folder / f"{name}.csv", index=False)
    (folder / "dataset.toml").write_text(
        f"""market = "{market}"
provider = "test"
source = "invented rows"
retrieved_at = 2026-06-30T12:00:00Z
authorisation = "test"
redistribution_allowed = false
is_synthetic = {str(synthetic).lower()}
[builtin_calendar]
start = 2025-01-02
end = 2026-06-30
""",
        encoding="utf-8",
    )
    return folder


@pytest.fixture
def paths(tmp_path):
    return RuntimePaths(tmp_path / "var")


def test_folder_updates(db, paths, prices, tmp_path):
    folder = write_folder(tmp_path / "data", prices, last=date(2026, 6, 26))
    assert add_source(db, folder, NOW) == "BIST"
    assert "son seans 2026-06-26" in update(db, BIST, NOW, paths)
    assert "yeni dosya yok" in update(db, BIST, NOW, paths)
    write_folder(folder, prices, last=date(2026, 6, 30))
    assert "son seans 2026-06-30" in update(db, BIST, NOW, paths)
    table = (folder / "daily_prices.csv").read_text(encoding="utf-8").splitlines()
    row = table[5].split(",")
    row[5] = str(float(row[5]) * 1.0001)
    (folder / "daily_prices.csv").write_text("\n".join([table[0], *table[1:5], ",".join(row), *table[6:]]), "utf-8")
    update(db, BIST, NOW, paths)
    events = db.rows("SELECT * FROM data_events WHERE code = 'GECMIS_DEGISTI'")
    assert len(events) == 1 and "1 kapanış" in events[0]["message"]


def test_wrong_rows_are_left_out_and_reported(db, paths, prices, tmp_path):
    table = prices.daily_prices.to_pandas()
    table.loc[100, "high"] = table.loc[100, "low"] / 2
    folder = write_folder(tmp_path / "data", prices, last=date(2026, 6, 30))
    table.drop(columns="provenance_id").to_csv(folder / "daily_prices.csv", index=False)
    add_source(db, folder, NOW)
    assert "1 hatalı satır" in update(db, BIST, NOW, paths)
    (event,) = db.rows("SELECT * FROM data_events")
    assert (event["code"], event["subject"]) == ("HATALI_SATIR", table.loc[100, "instrument_id"])


def test_synthetic_and_real_data_do_not_mix(db, paths, prices, tmp_path):
    with pytest.raises(UpdateError, match="sentetik"):
        store(db, prices, "x", NOW, snapshots=paths.snapshots, synthetic=False)
    folder = write_folder(tmp_path / "data", prices, last=date(2026, 6, 30), synthetic=True)
    add_source(db, folder, NOW)
    with pytest.raises(UpdateError, match="ayrı"):
        update(db, BIST, NOW, paths)
    assert not db.rows("SELECT * FROM snapshots")


def test_bist_without_prices_is_not_downloaded(db, prices, tmp_path):
    folder = write_folder(tmp_path / "data", prices, last=date(2026, 6, 30))
    (folder / "daily_prices.csv").unlink()
    with pytest.raises(UpdateError, match="izinli fiyat dosyası"):
        add_source(db, folder, NOW)


class FakeService:
    """Stands in for Twelve Data with invented prices."""

    terms = TERMS
    calls: list = []
    last = None

    def __init__(self, reference, *, cache):
        self.reference, self.market, self.unavailable = reference, reference.market, {}
        assert cache is not None

    def fetch(self, start, end):
        type(self).calls.append((start, end))
        table = synthetic_market(12, start=date(2025, 1, 2)).daily_prices.to_pandas()
        sessions = {s.day for s in US.sessions}
        table = table[table["date"].isin(sessions) & (table["date"] >= start) & (table["date"] <= (self.last or end))]
        source = f"fake-{start}-{end}"
        table["provenance_id"] = source
        entry = {**self.reference.provenance.to_pylist()[0], "provenance_id": source}
        from qlib_bist.data.schemas import SCHEMAS
        import pyarrow as pa

        result = {name: self.reference.tables.get(name, SCHEMAS[name].empty_table()) for name in SCHEMAS}
        result["daily_prices"] = pa.Table.from_pandas(table, SCHEMAS["daily_prices"], preserve_index=False)
        entries = [*self.reference.provenance.to_pylist(), entry]
        result["provenance"] = pa.Table.from_pylist(entries, schema=SCHEMAS["provenance"])
        return result


def test_us_updates_add_only_new_days(db, paths, prices, tmp_path, monkeypatch):
    folder = write_folder(tmp_path / "data", prices, last=date(2026, 6, 30), market="US")
    for name in ("daily_prices", "market_segments", "price_limits"):
        (folder / f"{name}.csv").unlink()
    text = (folder / "instruments.csv").read_text(encoding="utf-8").replace("XIST", "XNAS")
    (folder / "instruments.csv").write_text(text, encoding="utf-8")
    monkeypatch.setattr(FakeService, "calls", [])
    assert add_source(db, folder, NOW) == "US"
    first, second = (datetime(2026, 6, day, 12, tzinfo=ISTANBUL) for day in (24, 26))
    update(db, US, first, paths, provider=FakeService)
    assert "zaten güncel" in update(db, US, first, paths, provider=FakeService)
    update(db, US, second, paths, provider=FakeService)
    assert FakeService.calls == [
        (date(2025, 1, 2), date(2026, 6, 23)),
        (date(2026, 6, 3), date(2026, 6, 25)),
    ]
    runner = Runner(db, paths, load_settings(paths.paper), now=lambda: second)
    context = runner.context("US", second)
    assert context.last_session == date(2026, 6, 25) and context.incomplete(date(2026, 6, 25)) is None
    assert min(context.data.daily_prices["date"].to_pylist()) == date(2025, 1, 2)
    assert not db.rows("SELECT * FROM data_events")


class CountingSession:
    """Answers like Twelve Data with invented prices, and refuses after ``limit`` requests like an exhausted plan."""

    def __init__(self, limit=None, failure=None):
        self.asked, self.limit, self.failure = [], limit, failure

    def get(self, url, params, headers, **_):
        self.asked.append(dict(params))
        if self.failure and len(self.asked) > 5:
            raise self.failure
        status = 429 if self.limit is not None and len(self.asked) > self.limit else 200
        first, last = date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])
        days = [str(s.day) for s in US.sessions if first <= s.day < last]
        price = {"open": "10.0", "high": "11.0", "low": "9.0", "close": "10.5", "volume": "100"}
        meta = {"symbol": params["symbol"], "exchange": "NASDAQ", "currency": "USD", "mic_code": "XNGS"}
        answer = {"meta": meta, "values": [{"datetime": day, **price} for day in days], "status": "ok"}
        return CountingResponse(status, json.dumps(answer).encode())


class CountingResponse(io.BytesIO):
    def __init__(self, status, content):
        super().__init__(content)
        self.status_code, self.raw = status, self

    def read(self, size=-1, **_):
        return super().read(size)


def test_the_free_plan_is_used_sparingly(db, paths, prices, tmp_path):
    """An exhausted plan stops the update, finished answers are kept, and nothing is asked twice."""
    folder = write_folder(tmp_path / "data", prices, last=date(2026, 6, 30), market="US")
    for name in ("daily_prices", "market_segments", "price_limits"):
        (folder / f"{name}.csv").unlink()
    text = (folder / "instruments.csv").read_text(encoding="utf-8").replace("XIST", "XNAS")
    (folder / "instruments.csv").write_text(text, encoding="utf-8")
    toml = (folder / "dataset.toml").read_text(encoding="utf-8")
    (folder / "dataset.toml").write_text(toml.replace("start = 2025-01-02", "start = 2025-01-01"), encoding="utf-8")
    add_source(db, folder, NOW)
    now, pauses = datetime(2026, 6, 24, 12, tzinfo=ISTANBUL), []

    def run(session):
        def provider(reference, *, cache):
            return TwelveDataProvider(
                reference, api_key="k", cache=cache, session=session, sleep=pauses.append, now=lambda: now
            )

        return update(db, US, now, paths, provider=provider)

    first, second, third = CountingSession(limit=5), CountingSession(), CountingSession()
    lost = CountingSession(failure=requests.ConnectionError("Failed: /time_series?private"))
    with pytest.raises(ProviderError, match=r"reached \(ConnectionError\)$"):
        run(lost)
    assert len(lost.asked) == 6
    shutil.rmtree(paths.responses)
    with pytest.raises(ProviderError, match="429"):
        run(first)
    assert len(first.asked) == 6 and not db.rows("SELECT * FROM snapshots")  # no second try after the refusal
    run(second)
    assert len(second.asked) == 12 - 5
    assert "zaten güncel" in run(third) and third.asked == []
    # The first session, not the holiday before it: otherwise answers stored by other commands are not found.
    assert {request["start_date"] for request in first.asked} == {"2025-01-02"}
    assert min(pauses) >= 60 / 8  # at most 8 requests a minute
    assert scheduler.MAX_ATTEMPTS * 78 <= 800  # shares of the US list, credits a day


# Scheduler


@pytest.fixture
def runner(db, paths, prices, tmp_path):
    folder = write_folder(tmp_path / "data", prices, last=date(2026, 6, 30))
    add_source(db, folder, NOW - timedelta(days=10))
    paths.paper.mkdir(parents=True)
    rows = "\n".join(f"SYN{n:03d},s{n % 4}" for n in range(12))
    (paths.paper / "sektorler-BIST.csv").write_text(f"instrument_id,sector\n{rows}\n", encoding="utf-8")
    moment = [NOW]
    runner = Runner(db, paths, load_settings(paths.paper), now=lambda: moment[0])
    runner.moment = moment
    monitoring.authorise(
        db, "BIST", NOW - timedelta(days=10), "test"
    )  # these prices are too few for ``monitoring.start``
    return runner


def statuses(db, market="BIST"):
    return {row["job"]: row["status"] for row in db.rows("SELECT * FROM job_runs WHERE market = ?", [market])}


def test_jobs_run_once_per_session(runner, db):
    messages = runner.run_once()
    assert statuses(db) == dict.fromkeys(("veri", "dongu", "rapor", "aylik"), "TAMAMLANDI")
    assert any("DATA_UNAVAILABLE" in text for text in messages if text.startswith("[US]"))
    assert len(active_portfolios(db, "BIST")) == 4 and not active_portfolios(db, "US")
    assert db.rows("SELECT * FROM orders")
    assert runner.run_once(markets=["BIST"]) == []
    assert list((runner.folder / "yedekler").glob("otomatik-BIST-2026-06-30.db"))


def test_weekly_report_after_the_last_session_of_the_week(runner, db):
    runner.moment[0] = datetime(2026, 6, 26, 20, 0, tzinfo=ISTANBUL)
    runner.run_once(markets=["BIST"])
    assert statuses(db)["haftalik"] == "TAMAMLANDI"
    assert (runner.folder / "raporlar" / "BIST-2026-06-26-haftalik.md").is_file()


def test_missing_prices_are_retried_later_and_not_forever(runner, db, monkeypatch):
    runner.moment[0] = datetime(2026, 7, 1, 20, 0, tzinfo=ISTANBUL)  # the folder ends on 30 June
    runner.run_once(markets=["BIST"])
    assert statuses(db) == {"veri": "BEKLIYOR", "dongu": "BEKLIYOR"}
    assert not db.rows("SELECT * FROM orders") and not db.rows("SELECT * FROM valuations")
    assert runner.run_once(markets=["BIST"]) == []
    for _ in range(scheduler.MAX_ATTEMPTS + 3):
        runner.moment[0] += timedelta(minutes=31)
        runner.run_once(markets=["BIST"])
    assert db.one("SELECT max(attempts) AS n FROM job_runs")["n"] == scheduler.MAX_ATTEMPTS


def test_an_error_in_one_job_is_recorded(runner, db, monkeypatch):
    def fail(*_, **__):
        raise ZeroDivisionError("x")

    monkeypatch.setattr(scheduler, "run_cycle", fail)
    assert any("ZeroDivisionError" in text for text in runner.run_once(markets=["BIST"]))
    assert statuses(db) == {"veri": "TAMAMLANDI", "dongu": "HATA"}
    monkeypatch.undo()
    runner.run_once(markets=["BIST"], manual=True)
    assert statuses(db)["rapor"] == "TAMAMLANDI"


def test_a_failed_download_does_not_touch_the_portfolios(runner, db, monkeypatch):
    runner.run_once(markets=["BIST"])
    before = db.rows("SELECT * FROM valuations"), db.rows("SELECT * FROM orders")
    runner.moment[0] = datetime(2026, 7, 1, 20, 0, tzinfo=ISTANBUL)

    def offline(*_, **__):
        raise ProviderError("Twelve Data cannot be reached (ConnectionError)")

    monkeypatch.setattr(scheduler, "update", offline)
    assert any("cannot be reached" in text for text in runner.run_once(markets=["BIST"]))
    assert (db.rows("SELECT * FROM valuations"), db.rows("SELECT * FROM orders")) == before
    states = {row["job"]: row["status"] for row in db.rows("SELECT * FROM job_runs WHERE session = '2026-07-01'")}
    assert states == {"veri": "HATA", "dongu": "BEKLIYOR"}  # the old prices are not used for the new session


def test_interrupted_jobs_are_repeated(runner, db):
    runner._begin("dongu", "BIST", date(2026, 6, 30), NOW)
    assert recover(db, NOW) == 1 and statuses(db)["dongu"] == "YARIDA_KALDI"
    runner.run_once(markets=["BIST"])
    assert statuses(db)["dongu"] == "TAMAMLANDI"
    assert db.one("SELECT attempts FROM job_runs WHERE job = 'dongu'")["attempts"] == 2


def test_only_one_run_at_a_time(runner):
    with exclusive(runner.folder, "is"), pytest.raises(AlreadyRunning):
        runner.run_once()
    with exclusive(runner.folder, "bot"), pytest.raises(AlreadyRunning):
        runner.run_forever(print)
    assert not scheduler.is_running(runner.folder)


def test_stop_request(runner, db):
    pauses, shown = [], []

    def pause(seconds):
        pauses.append(seconds)
        assert scheduler.is_running(runner.folder)
        if len(pauses) == 3:
            db.set_control(scheduler.STOP, "1")

    runner.run_forever(shown.append, sleep=pause)
    assert len(pauses) == 3 and len(shown) == len(set(shown))
    assert db.control(scheduler.STOP) is None and not scheduler.is_running(runner.folder)


def test_changed_snapshot_is_refused(runner, db):
    runner.run_once(markets=["BIST"])
    name = db.one("SELECT name FROM snapshots")["name"]
    manifest = runner.paths.snapshots / name / "manifest.json"
    manifest.write_text(manifest.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(ValueError, match="değişmiş"):
        runner.context("BIST", NOW)


# Reports and command line


def test_reports(runner, db):
    runner.run_once(markets=["BIST"])
    folder = runner.folder / "raporlar"
    text = (folder / "BIST-2026-06-30-gunluk.md").read_text(encoding="utf-8")
    content = json.loads((folder / "BIST-2026-06-30-gunluk.json").read_text(encoding="utf-8"))
    for part in ("sanal parayla", "SEÇİM YANLILIĞI", "EKSİK KURUMSAL İŞLEM", "varsayımdır", "0/126 seans"):
        assert part in text
    assert content["currency"] == "TRY" and not content["is_synthetic"]
    assert content["portfolios"][0]["benchmark_return"] is None  # not replaced by another market
    assert all(order["explanation"] for order in content["portfolios"][0]["proposed"])


def cli(paths, *arguments, now=NOW):
    return main(list(arguments), paths=paths, now=lambda: now)


def test_commands_without_data(paths, capsys, monkeypatch):
    assert cli(paths, "durum") == 0
    output = capsys.readouterr().out
    assert output.count("DATA_UNAVAILABLE") == 2 and output.index("BIST") < output.index("US")
    for command in ("bakiye", "pozisyonlar", "emirler", "reddedilenler", "islemler", "risk", "modeller", "dogrula"):
        assert cli(paths, command) == 0
    assert cli(paths, "rapor", "--pazar", "BIST") == 0
    assert "DATA_UNAVAILABLE" in capsys.readouterr().out
    assert cli(paths, "calistir") == 0 and cli(paths, "durdur") == 0 and cli(paths, "yardim") == 0
    assert cli(paths, "bakiye", "--demo") == 1  # there is no demo yet
    assert "HATA" in capsys.readouterr().err


def test_halt_commands(paths, capsys, monkeypatch):
    assert cli(paths, "acil-durdur", "--neden", "deneme") == 0
    assert cli(paths, "durum") == 0
    assert "ACİL DURDURMA (tüm portföyler): deneme" in capsys.readouterr().out
    release = ("durdurmayi-kaldir", "--neden", "incelendi")
    for answer in ("", "evet", PHRASE.lower()):
        monkeypatch.setattr("builtins.input", lambda _, answer=answer: answer)
        assert cli(paths, *release) == 1
    monkeypatch.setattr("builtins.input", lambda _: PHRASE)
    assert cli(paths, *release) == 0
    assert cli(paths, *release) == 1


def test_whole_day_through_the_command_line(paths, prices, tmp_path, capsys):
    folder = write_folder(tmp_path / "data", prices, last=date(2026, 6, 30))
    paths.paper.mkdir(parents=True)
    rows = "\n".join(f"SYN{n:03d},s{n % 4}" for n in range(12))
    (paths.paper / "sektorler-BIST.csv").write_text(f"instrument_id,sector\n{rows}\n", encoding="utf-8")
    evening = datetime(2026, 6, 29, 20, 0, tzinfo=ISTANBUL)
    assert cli(paths, "veri-al", str(folder), now=evening) == 0
    assert cli(paths, "yeni-surum", "BIST", "momentum") == 1  # nothing opens a portfolio before the start
    with Database(paths.paper / "paper.db") as db:
        monitoring.authorise(db, "BIST", evening, "test")
    assert cli(paths, "calistir", "--pazar", "BIST", now=evening) == 0
    assert cli(paths, "calistir", "--pazar", "BIST") == 0
    for command in ("pozisyonlar", "islemler", "emirler", "dogrula", "yedekle"):
        assert cli(paths, command) == 0
    output = capsys.readouterr().out
    assert "adet, ortalama maliyet" in output and "ALIM" in output and "Sorun bulunmadı." in output
    assert cli(paths, "yeni-surum", "BIST", "momentum") == 0
    (copy,) = (paths.paper / "yedekler").glob("paper-*.db")
    assert cli(paths, "geri-yukle", str(copy), "--onay", "hayır") == 1
    assert cli(paths, "geri-yukle", str(copy), "--onay", PHRASE) == 0
    assert cli(paths, "veri-onayla", "BIST", "2026-06-30", "SYN001", "--neden", "kontrol edildi") == 0
    assert cli(paths, "veri-onayla", "BIST", "2026-04-23", "--neden", "tatil") == 1


def test_no_credentials_are_stored(runner, db, monkeypatch):
    monkeypatch.setenv("TWELVE_DATA_API_KEY", "secret-value-123")
    runner.run_once()
    runner.report("BIST")
    files = [path for path in runner.folder.rglob("*") if path.is_file()] + [db.path]
    assert len(files) > 3
    assert not any(b"secret-value-123" in path.read_bytes() for path in files if path.suffix != ".lock")
    columns = [row["sql"] for row in db.rows("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL")]
    assert not re.search("key_|api_|password|token|secret", " ".join(columns), re.IGNORECASE)


def test_launcher_changes_nothing_in_windows():
    text = (REPOSITORY_ROOT / "bot.cmd").read_text(encoding="ascii")
    assert not re.search("schtasks|reg |startup|powershell|runas", text, re.IGNORECASE)
    package = Path(database.__file__).parent
    source = " ".join(path.read_text(encoding="utf-8") for path in package.glob("*.py"))
    assert not re.search(r"schtasks|winreg|subprocess|os\.system|Startup", source)


def test_demo(paths, capsys):
    assert cli(paths, "demo", "--seans", "3") == 0
    assert "SENTETİK DEMO" in capsys.readouterr().out
    assert not (paths.paper / "paper.db").exists()
    assert cli(paths, "modeller", "--demo") == 0
    assert capsys.readouterr().out.count(": UNVALIDATED") == 2
    assert cli(paths, "durum", "--demo") == 0
    demo = RuntimePaths(paths.paper / "demo")
    (report,) = (demo.paper / "raporlar").glob("SENTETIK-*.md")
    assert "SENTETİK VERİ" in report.read_text(encoding="utf-8")


def test_every_version_stays_visible(runner, paths, capsys):
    runner.run_once(markets=["BIST"])
    runner.db.backup(paths.paper / "paper.db")  # the fixture keeps its database elsewhere
    assert cli(paths, "yeni-surum", "BIST", "momentum") == 0
    assert cli(paths, "degerlendirme") == 0
    output = capsys.readouterr().out
    assert "Momentum (12-1 ay), sürüm 1 (kapatıldı)" in output and "sürüm 2 (izleniyor)" in output
    assert "Hiçbir model kendiliğinden" in output
