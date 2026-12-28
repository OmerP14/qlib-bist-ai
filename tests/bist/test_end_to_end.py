"""The whole way of BIST data on invented prices: folder, checks, model, portfolios, reports, messages and pages.

Prices are invented, but handed over like permitted data, because the program must
treat them the same way. They exist only in the temporary folder of the test.
"""

import json
import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from test_monitoring import as_real

from qlib_bist.config.paths import REPOSITORY_ROOT, RuntimePaths
from qlib_bist.data.synthetic import synthetic_market
from qlib_bist.paper_trading.__main__ import PHRASE, main
from qlib_bist.paper_trading.database import Database
from qlib_bist.paper_trading.engine import market_clock

BIST = market_clock("BIST")
DAYS = [s.day for s in BIST.sessions if date(2026, 6, 16) <= s.day <= date(2026, 6, 30)]
NEWS = "tarih;baslik;metin;kod;adres\n{day} 12:00;SYN001 yeni sözleşme imzaladı;Uydurma metin;SYN001;https://example.com/a\n"


def write(folder, data, last):
    """Write the prices known after a session, like a daily delivery of files."""
    folder.mkdir(exist_ok=True)
    for name in ("instruments", "daily_prices", "market_segments", "price_limits", "corporate_actions"):
        table = getattr(data, name).to_pandas().drop(columns="provenance_id")
        if name == "daily_prices":
            table = table[table["date"] <= last]
        if name == "corporate_actions":
            table["announced_at"] = [moment.isoformat() for moment in table["announced_at"]]
        if name == "daily_prices":
            table.to_parquet(folder / f"{name}.parquet", index=False)  # both formats in one folder
        else:
            table.to_csv(folder / f"{name}.csv", index=False)
    (folder / "dataset.toml").write_text(
        """market = "BIST"
provider = "test"
source = "invented rows"
retrieved_at = 2026-06-30T12:00:00Z
authorisation = "test"
redistribution_allowed = false
is_synthetic = false
[builtin_calendar]
start = 2021-01-04
end = 2026-06-30
""",
        encoding="utf-8",
    )


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Eleven sessions of a user who does everything on the command line."""
    base = tmp_path_factory.mktemp("whole")
    paths, folder = RuntimePaths(base / "var"), base / "var" / "datasets" / "bist"
    folder.parent.mkdir(parents=True)
    paths.paper.mkdir(parents=True)
    data = as_real(synthetic_market(24, start=date(2021, 1, 4), seed=5))
    rows = "\n".join(f"SYN{n:03d},s{n % 6}" for n in range(24))
    (paths.paper / "sektorler-BIST.csv").write_text(f"instrument_id,sector\n{rows}\n", encoding="utf-8")
    (paths.paper / "ayarlar.toml").write_text("[telegram]\netkin = true\ndeneme = true\n", encoding="utf-8")
    news = base / "haber.csv"
    news.write_text(NEWS.format(day=DAYS[3]), encoding="utf-8")

    def run(*arguments, day, minutes=5):
        now = BIST.ready_at(day) + timedelta(minutes=minutes)
        return main(list(arguments), paths=paths, now=lambda: now)

    write(folder, data, DAYS[0])
    assert run("veri-kontrol", str(folder), day=DAYS[0]) == 0
    assert run("veri-al", str(folder), day=DAYS[0]) == 0
    assert run("izlemeyi-baslat", "BIST", "--onay", PHRASE, day=DAYS[0]) == 0
    for number, day in enumerate(DAYS):
        write(folder, data, day)
        assert run("calistir", "--pazar", "BIST", day=day) == 0
        if number == 3:
            permission = "Kendi yazdığım uydurma metin"
            assert run("haber-al", str(news), "--kaynak", "test", "--izin", permission, day=day, minutes=9) == 0
        assert run("calistir", "--pazar", "BIST", day=day, minutes=20) == 0  # nothing is done twice
    return paths, data, run


@pytest.fixture
def db(world):
    with Database(world[0].paper / "paper.db") as opened:
        yield opened


def test_every_session_was_processed_once_and_nothing_failed(db):
    assert db.check() == []
    portfolios = db.rows("SELECT * FROM portfolios")
    assert len(portfolios) == 6 and not any(row["is_synthetic"] for row in portfolios)
    for row in portfolios:
        sessions = db.rows("SELECT session FROM valuations WHERE portfolio_id = ? ORDER BY session", [row["id"]])
        assert [value["session"] for value in sessions] == [str(day) for day in DAYS]
    jobs = db.rows("SELECT * FROM job_runs")
    assert {job["status"] for job in jobs} == {"TAMAMLANDI"} and {job["attempts"] for job in jobs} == {1}
    assert {job["job"] for job in jobs} == {"veri", "dongu", "rapor", "haftalik", "aylik"}


def test_the_books_balance(world, db):
    """Rebuild cash, positions and value from the single movements."""
    prices = world[1].daily_prices.to_pandas().set_index(["instrument_id", "date"])["close"]
    for row in db.rows("SELECT * FROM portfolios"):
        moves = db.rows("SELECT * FROM transactions WHERE portfolio_id = ? ORDER BY id", [row["id"]])
        for value in db.rows("SELECT * FROM valuations WHERE portfolio_id = ?", [row["id"]]):
            known = [move for move in moves if move["session"] <= value["session"]]
            cash = row["capital"] + sum(move["amount"] for move in known)
            assert value["settled_cash"] + value["unsettled_cash"] == pytest.approx(cash)
            held = {}
            for move in known:
                if move["instrument"]:
                    held[move["instrument"]] = held.get(move["instrument"], 0) + (move["shares"] or 0)
            day = date.fromisoformat(value["session"])
            worth = sum(shares * prices[code, day] for code, shares in held.items() if shares)
            assert value["value"] == pytest.approx(cash + worth) and value["settled_cash"] >= -1e-6
            assert all(shares >= 0 for shares in held.values())


def test_orders_use_only_what_was_known(world, db):
    opens = world[1].daily_prices.to_pandas().set_index(["instrument_id", "date"])["open"]
    trades = db.rows(
        "SELECT e.*, o.instrument, o.decision_session, o.recorded_at AS ordered FROM executions e JOIN orders o ON o.id = e.order_id"
    )
    assert len(trades) > 50
    for trade in trades:
        day = date.fromisoformat(trade["session"])
        assert BIST.after(date.fromisoformat(trade["decision_session"])) <= day
        assert datetime.fromisoformat(trade["ordered"]) < BIST.session(day).opens
        paid, opening = trade["price"], opens[trade["instrument"], day]
        assert (paid >= opening - 1e-9) if trade["shares"] > 0 else (paid <= opening + 1e-9)
        assert trade["commission"] > 0
    rejected = db.rows("SELECT * FROM orders WHERE approved = 0")
    assert all(order["reasons"] != "[]" and order["explanation"] for order in rejected)


def test_models_signals_news_reports_and_the_dry_run(world, db, capsys):
    paths, _, run = world
    status = {
        row["model_status"]
        for row in db.rows("SELECT model_status FROM strategy_versions WHERE model_version IS NOT NULL")
    }
    assert status == {"UNVALIDATED"}
    assert db.one("SELECT count(*) AS n FROM signals")["n"] >= 24
    assert db.one("SELECT count(*) AS n FROM news")["n"] == 1
    names = {path.name for path in (paths.paper / "raporlar").glob("*.md")}
    assert {"BIST-2026-06-30-gunluk.md", "BIST-2026-06-26-haftalik.md", "BIST-2026-06-30-aylik.md"} <= names
    report = json.loads((paths.paper / "raporlar" / "BIST-2026-06-30-aylik.json").read_text(encoding="utf-8"))
    assert all(p["prospective"]["sessions"] == len(DAYS) - 1 for p in report["portfolios"])
    sent = {row["status"] for row in db.rows("SELECT status FROM deliveries")}
    assert not sent and db.rows("SELECT * FROM notifications")  # prepared, never sent
    capsys.readouterr()
    assert run("bildirim-onizle", day=DAYS[-1]) == 0
    assert "Hiçbir şey gönderilmedi" in capsys.readouterr().out
    assert run("sirket-analiz", "SYN001", day=DAYS[-1]) == 0
    shown = capsys.readouterr().out
    assert "UNVALIDATED" in shown and "SYN001" in shown


def test_all_pages_show_the_records(monkeypatch, world, db):
    pytest.importorskip("streamlit")
    from test_dashboard import page, text_of

    from qlib_bist.dashboard import queries, workspace
    from qlib_bist.dashboard.app import PAGES
    from qlib_bist.paper_trading.reports import number

    now = BIST.ready_at(DAYS[-1]) + timedelta(minutes=30)
    original = workspace.Workspace.__init__

    def fixed(self, *arguments, **options):
        original(self, *arguments, **{**options, "now": lambda: now, "env_file": Path("no.env")})

    monkeypatch.setattr(workspace.Workspace, "__init__", fixed)
    shown = {}
    for address in PAGES:
        test = page(monkeypatch, world[0], address, "bist")
        assert not test.exception and not test.error, address
        shown[address] = text_of(test)
        assert "SENTETİK DEMO" not in shown[address] and "UNAVAILABLE: izinli" not in shown[address]
    row = queries.portfolios(db, "BIST")[0]
    last = db.one("SELECT * FROM valuations WHERE portfolio_id = ? ORDER BY session DESC", [row["id"]])
    assert number(last["value"]) in shown["genel-bakis"] and number(last["settled_cash"]) in shown["genel-bakis"]
    held = {r["instrument"] for r in db.rows("SELECT instrument FROM positions WHERE portfolio_id = ?", [row["id"]])}
    assert held and all(code in shown["portfoy"] for code in held)
    assert "yeni sözleşme" in shown["haberler"].replace("\\", "")
    assert f"{len(DAYS) - 1} / 126" in shown["karsilastirma"]


KILLED = """
import sys, time
from datetime import datetime
from pathlib import Path
from qlib_bist.config.paths import RuntimePaths
from qlib_bist.paper_trading import engine
from qlib_bist.paper_trading.__main__ import main

original, calls = engine._Portfolio.value, []

def slow(self, session):
    original(self, session)
    calls.append(1)
    if len(calls) == 3:  # inside the transaction of the third portfolio
        Path(sys.argv[2]).write_text("x")
        time.sleep(60)

engine._Portfolio.value = slow
moment = datetime.fromisoformat(sys.argv[3])
main(["calistir", "--pazar", "BIST"], paths=RuntimePaths(Path(sys.argv[1])), now=lambda: moment)
"""


def records(file):
    with Database(file) as db:
        assert db.check() == []
        return {
            name: db.rows(f"SELECT {columns} FROM {name} ORDER BY 1, 2, 3, 4")
            for name, columns in (
                ("valuations", "portfolio_id, session, value, settled_cash"),
                ("orders", "portfolio_id, decision_session, instrument, approved, status"),
                ("positions", "portfolio_id, instrument, shares, average_cost"),
                ("transactions", "portfolio_id, session, instrument, kind, amount"),
            )
        }


def test_a_killed_process_leaves_no_half_session(tmp_path):
    """Kill a real process in the middle of a cycle, start again and compare with a run that was never disturbed."""
    data, first, second = as_real(synthetic_market(24, start=date(2021, 1, 4), seed=5)), DAYS[0], DAYS[1]
    moment = BIST.ready_at(second) + timedelta(minutes=5)
    files = {}
    for name in ("calm", "killed"):
        paths, folder = RuntimePaths(tmp_path / name), tmp_path / f"data-{name}"
        paths.paper.mkdir(parents=True)
        rows = "\n".join(f"SYN{n:03d},s{n % 6}" for n in range(24))
        (paths.paper / "sektorler-BIST.csv").write_text(f"instrument_id,sector\n{rows}\n", encoding="utf-8")
        evening = lambda: BIST.ready_at(first) + timedelta(minutes=5)  # noqa: E731
        write(folder, data, first)
        assert main(["veri-al", str(folder)], paths=paths, now=evening) == 0
        assert main(["izlemeyi-baslat", "BIST", "--onay", PHRASE], paths=paths, now=evening) == 0
        assert main(["calistir", "--pazar", "BIST"], paths=paths, now=evening) == 0
        write(folder, data, second)
        files[name] = paths.paper / "paper.db"
        if name == "killed":
            signal, script = tmp_path / "now", tmp_path / "run.py"
            script.write_text(KILLED, encoding="utf-8")
            environment = {**os.environ, "PYTHONPATH": str(REPOSITORY_ROOT), "PYTHONUTF8": "1"}
            command = [sys.executable, str(script), str(paths.root), str(signal), moment.isoformat()]
            process = subprocess.Popen(command, env=environment, stdout=subprocess.DEVNULL)
            end = time.monotonic() + 50
            while not signal.exists() and process.poll() is None and time.monotonic() < end:
                time.sleep(0.05)
            assert signal.exists()
            process.kill()
            process.wait(10)
            with Database(files[name]) as db:
                done = db.one("SELECT count(*) AS n FROM valuations WHERE session = ?", [str(second)])["n"]
                assert done == 2 and db.check() == []  # two portfolios completely, the third not at all
        assert main(["calistir", "--pazar", "BIST"], paths=paths, now=lambda: moment) == 0
    with Database(files["killed"]) as db:
        assert db.rows("SELECT * FROM audit WHERE action = 'yarıda kalan işler'")
    assert records(files["killed"]) == records(files["calm"])
