"""The local dashboard, on invented prices: pages, isolation, confirmations, uploads and secrets."""

import ast
import hashlib
import importlib
import re
import shutil
import threading
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402
from synthetic_market import build, synthetic_rows  # noqa: E402

import qlib_bist  # noqa: E402
from qlib_bist.config.paths import REPOSITORY_ROOT, RuntimePaths  # noqa: E402
from qlib_bist.dashboard import __main__ as launcher  # noqa: E402
from qlib_bist.dashboard import actions, charts, indicators, menu, process, queries, ui  # noqa: E402
from qlib_bist.dashboard.app import PAGES  # noqa: E402
from qlib_bist.dashboard.jobs import Busy, Jobs, Tickets, explain  # noqa: E402
from qlib_bist.dashboard.views.lab import guide  # noqa: E402
from qlib_bist.dashboard.workspace import MODES, Workspace  # noqa: E402
from qlib_bist.data import save_snapshot  # noqa: E402
from qlib_bist.data.synthetic import synthetic_market  # noqa: E402
from qlib_bist.paper_trading.database import (  # noqa: E402
    MIGRATIONS,
    Database,
    DatabaseError,
    ReadOnlyDatabase,
)
from qlib_bist.paper_trading.demo import run_demo  # noqa: E402
from qlib_bist.paper_trading.engine import ALL, market_clock  # noqa: E402
from qlib_bist.paper_trading.scheduler import AlreadyRunning, exclusive  # noqa: E402
from qlib_bist.paper_trading.settings import SETTINGS_FILE, load_settings, save_market  # noqa: E402
from qlib_bist.paper_trading.updates import store  # noqa: E402
from qlib_bist.security.secrets import redact  # noqa: E402

NOW = datetime(2026, 7, 1, 17, 0, tzinfo=timezone.utc)
SECRET = "123456789:AAsecretsecretsecretsecretsecret_x"
KEY = "invented-key-value"
PACKAGE = Path(qlib_bist.__file__).parent


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    """A runtime directory that holds a demo and nothing else."""
    paths = RuntimePaths(tmp_path_factory.mktemp("panel"))
    run_demo(paths, lambda text: None, sessions=24, shares=24)
    return paths


@pytest.fixture(autouse=True)
def no_programs(monkeypatch):
    """No test may start a real bot, even if the check under test is broken."""

    def refuse(*args, **options):
        raise AssertionError("a test tried to start a program")

    monkeypatch.setattr(process.subprocess, "Popen", refuse)


def workspace(paths, mode="demo", **options):
    return Workspace(MODES[mode], paths, **{"now": lambda: NOW, "env_file": paths.root / "no.env", **options})


def opened(address):
    """The program that AppTest runs. It must import everything itself."""
    from qlib_bist.dashboard.app import render

    render(address)


def page(monkeypatch, paths, address, mode="demo"):
    monkeypatch.setenv("QLIB_BIST_VAR", str(paths.root))
    test = AppTest.from_function(opened, args=(address,), default_timeout=90)
    test.query_params["mod"] = mode
    return test.run()


def text_of(test):
    """Everything a person could read on the page."""
    parts = []
    for kind in ("title", "header", "subheader", "markdown", "caption", "text", "warning", "error", "success", "html"):
        parts += [str(getattr(element, "value", "") or element.proto) for element in test.get(kind)]
    parts += [table.value.to_string() for table in test.dataframe]
    return "\n".join(parts)


def button(test, title):
    return next(found for found in test.button if found.label == title)


# Pages


@pytest.mark.parametrize("address", list(PAGES))
def test_every_demo_page_renders_and_says_that_it_is_invented(monkeypatch, root, address):
    test = page(monkeypatch, root, address)
    assert not test.exception and not test.error
    assert test.title[0].value == PAGES[address][1]
    assert "Fiyatlar, şirketler, haberler ve sonuçlar uydurmadır" in text_of(test)
    assert "SENTETİK DEMO" in text_of(test)


@pytest.mark.parametrize("address", list(PAGES))
def test_real_bist_pages_show_missing_data_and_never_the_demo(monkeypatch, root, address):
    test = page(monkeypatch, root, address, "bist")
    shown = text_of(test)
    assert not test.exception and not test.error
    assert "DATA_UNAVAILABLE" in shown
    assert "SYN0" not in shown and "SENTETİK DEMO" not in shown
    assert not (root.paper / "paper.db").exists()  # looking at the page creates nothing


def test_opening_a_page_changes_nothing_and_starts_nothing(monkeypatch, root):
    def refuse(*args, **options):
        raise AssertionError("must not run")

    monkeypatch.setattr(process.subprocess, "Popen", refuse)
    monkeypatch.setattr("qlib_bist.paper_trading.scheduler.Runner.run_once", refuse)
    before = workspace(root).file.read_bytes()
    for mode in MODES:
        for address in ("genel-bakis", "sistem"):
            assert not page(monkeypatch, root, address, mode).exception
    assert workspace(root).file.read_bytes() == before


def test_the_mode_can_be_changed_and_an_unknown_one_means_real_bist(monkeypatch, root):
    test = page(monkeypatch, root, "genel-bakis", "nonsense")
    assert "DATA_UNAVAILABLE" in text_of(test)
    button(test, "Sentetik demoya geç").click().run()
    assert "SENTETİK DEMO" in text_of(test)


def test_the_labs_models_are_unvalidated(monkeypatch, root):
    test = page(monkeypatch, root, "laboratuvar")
    assert "Bütün modeller UNVALIDATED durumundadır" in test.warning[0].value
    models = test.dataframe[0].value
    assert len(models) == 2 and set(models["Durum"]) == {"UNVALIDATED"} and set(models["Eğitim verisi"]) == {"sentetik"}
    assert "/ 126 seans" in "".join(str(bar.proto) for bar in test.get("progress")).replace("\\", "")


def test_stock_page_keeps_its_parts_separate_and_gives_no_score(monkeypatch, root):
    test = page(monkeypatch, root, "hisse")
    titles = [tab.label for tab in test.tabs]
    assert titles == ["Teknik", "Temel", "Yapay zekâ", "Haberler", "KAP", "Riskler", "Eksikler ve kaynak"]
    assert not re.search(r"güven (oranı|skoru)|kesin kazanç", text_of(test), re.I)


def test_errors_are_shown_without_a_traceback_or_a_secret(monkeypatch, root, tmp_path):
    monkeypatch.setattr("qlib_bist.dashboard.workspace.REPOSITORY_ROOT", tmp_path)

    def broken(self):
        raise ValueError(f"cannot open https://x/bot{SECRET}/send")

    monkeypatch.setattr("qlib_bist.dashboard.workspace.Workspace.open", broken)
    test = page(monkeypatch, root, "portfoy")
    assert not test.exception and "AAsecret" not in text_of(test) and "\\*\\*\\*" in test.error[0].value


# Calculations


def test_the_page_repeats_the_figures_of_the_database(root):
    ws = workspace(root)
    with ws.open() as db:
        rows = queries.portfolios(db, "BIST")
        assert [row["name"] for row in rows] == [strategy.name for strategy in queries.STRATEGIES] and len(rows) == 6
        for row in rows:
            curve = queries.equity(db, row["id"])
            assert curve["value"].iloc[0] == row["config"]["costs"]["capital"] and len(curve) == 24
            amount, share = queries.daily_change(curve)
            assert amount == pytest.approx(curve["value"].iloc[-1] - curve["value"].iloc[-2])
            assert share == pytest.approx(curve["value"].iloc[-1] / curve["value"].iloc[-2] - 1)
            peak = curve["value"].cummax()
            assert curve["drawdown"].to_numpy() == pytest.approx((curve["value"] / peak - 1).to_numpy())
        table, title = queries.comparison(db, "BIST")
        assert title == "Al ve tut" and list(table["name"]) == [row["name"] for row in rows]  # fixed, not by profit
        first = queries.equity(db, rows[1]["id"])["value"]
        assert table["net_return"][1] == pytest.approx(first.iloc[-1] / first.iloc[0] - 1)


def test_young_portfolios_get_no_yearly_figures(tmp_path):
    paths = RuntimePaths(tmp_path)
    run_demo(paths, lambda text: None, sessions=5, shares=12)
    with workspace(paths).open() as db:
        table, _ = queries.comparison(db, "BIST")
    assert set(table["sessions"]) == {4} and "sharpe" not in table and "annual_return" not in table


def test_rsi_and_macd_match_a_slow_calculation():
    close = pd.DataFrame({"A": 50 + np.cumsum(np.random.default_rng(3).normal(size=120))})["A"]
    change = close.diff()
    gain = loss = None
    for value in change[1:]:
        up, down = max(value, 0.0), max(-value, 0.0)
        gain = up if gain is None else gain * 13 / 14 + up / 14
        loss = down if loss is None else loss * 13 / 14 + down / 14
    assert indicators.rsi(close).iloc[-1] == pytest.approx(100 * gain / (gain + loss))
    assert indicators.rsi(close).iloc[:14].isna().all()

    def average(values, span):
        result = None
        for value in values:
            result = value if result is None else result + 2 / (span + 1) * (value - result)
        return result

    table = indicators.macd(close)
    assert table["macd"].iloc[-1] == pytest.approx(average(close, 12) - average(close, 26))
    assert table["signal"].iloc[-1] == pytest.approx(average(table["macd"].dropna(), 9))
    assert (table["histogram"].dropna() == (table["macd"] - table["signal"]).dropna()).all()


def test_candles_and_charts_draw_the_stored_prices(root):
    ws = workspace(root)
    with ws.open() as db:
        context = ws.context(db)
        scanned = queries.scanner(db, context)
    table = indicators.candles(context, "SYN003")
    assert (table["high"] >= table[["open", "close"]].max(axis=1) - 1e-9).all()
    assert table["close"].iloc[-1] == pytest.approx(scanned.loc["SYN003", "close"])
    figure = charts.price_chart(table.tail(60), [20], rsi=True, macd=True)
    candle = next(trace for trace in figure.data if trace.type == "candlestick")
    assert list(candle.close) == pytest.approx(list(table["close"].tail(60)))
    value = pd.Series([200.0, 210.0], index=pd.to_datetime(["2026-06-29", "2026-06-30"]))
    line = charts.equity_chart({"al_ve_tut": ("Al ve tut", value)}).data[0]
    assert list(line.y) == pytest.approx([100, 105])


def test_turkish_numbers():
    assert (ui.signed(-0.0123), ui.signed(0.5), ui.signed(0.0), ui.signed(None)) == (
        "−%1,23",
        "+%50,00",
        "%0,00",
        "yok",
    )


# Isolation of the demo and consistency of the database


def test_demo_and_real_data_never_share_a_file(root):
    demo, real, us = (workspace(root, mode) for mode in ("demo", "bist", "us"))
    assert demo.file != real.file == us.file and real.folder in demo.file.parents
    assert demo.paths.snapshots != real.paths.snapshots and demo.registry.path != real.registry.path


@pytest.mark.parametrize(
    "action",
    [
        lambda ws: actions.start_bot(ws, print),
        actions.stop_bot,
        lambda ws: actions.run_cycle(ws, print),
        lambda ws: actions.update_data(ws, print),
        lambda ws: actions.choose_data(ws, "x", print),
        actions.back_up,
        lambda ws: actions.new_version(ws, "ridge", actions.PHRASE),
        lambda ws: actions.begin_monitoring(ws, print, actions.PHRASE),
        lambda ws: actions.judge_data(ws, "x"),
        actions.make_template,
        lambda ws: actions.trial(ws, "x"),
        lambda ws: actions.save_settings(ws, {}, actions.PHRASE),
        lambda ws: actions.refresh_news(ws, print),
        lambda ws: actions.import_news(ws, "a.csv", b"", "source", "a permission"),
        lambda ws: actions.send_test(ws, actions.PHRASE),
    ],
)
def test_actions_on_real_records_are_refused_in_the_demo(root, action):
    before = workspace(root).file.read_bytes()
    with pytest.raises(ValueError, match="Demo modunda"):
        action(workspace(root))
    assert workspace(root).file.read_bytes() == before


def test_invented_prices_in_the_real_database_block_every_action(tmp_path):
    paths = RuntimePaths(tmp_path)
    ws = workspace(paths, "bist")
    ws.folder.mkdir(parents=True)
    with Database(ws.file) as db:
        data = synthetic_market(5, start=date(2026, 1, 5))
        store(db, data, "mixed", NOW, snapshots=paths.snapshots, synthetic=True)
    with pytest.raises(DatabaseError, match="Sentetik ve gerçek"):
        actions.run_cycle(ws, print)


def test_the_display_cannot_write_and_never_creates_or_upgrades_a_file(tmp_path):
    file = tmp_path / "paper.db"
    with ReadOnlyDatabase(file) as db:
        assert db.rows("SELECT * FROM portfolios") == []
        with pytest.raises(Exception, match="readonly"):
            db.set_control("x", "1")  # would be lost without a word
    assert not file.exists()
    with Database(file) as db:
        db.set_control("x", "1")
    before = file.read_bytes()
    with ReadOnlyDatabase(file) as db:
        assert db.control("x") == "1" and db.check() == []
        with pytest.raises(Exception, match="readonly"):
            db.set_control("x", "2")
    assert file.read_bytes() == before
    foreign = tmp_path / "other.db"
    foreign.write_bytes(b"not a database, only some text that is long enough" * 30)
    with pytest.raises(DatabaseError):
        ReadOnlyDatabase(foreign)


def test_an_old_database_is_shown_from_a_copy(tmp_path):
    import sqlite3

    from qlib_bist.paper_trading import database

    file = tmp_path / "paper.db"
    connection = sqlite3.connect(file)
    connection.executescript(MIGRATIONS[0])
    connection.execute("PRAGMA user_version = 1")
    connection.execute(f"PRAGMA application_id = {database._APPLICATION_ID}")
    connection.commit()
    connection.close()
    before = file.read_bytes()
    with ReadOnlyDatabase(file) as db:
        assert db.rows("SELECT * FROM news") == []  # a table of a later version
    assert file.read_bytes() == before


# Confirmations and work that must happen once


def test_a_ticket_is_good_for_one_action():
    tickets = Tickets()
    ticket = tickets.issue()
    assert tickets.use(ticket) and not tickets.use(ticket) and not tickets.use("made up")


def test_only_one_slow_job_at_a_time():
    jobs, go, done = Jobs(), threading.Event(), []

    def work(show):
        go.wait(10)
        done.append(1)
        show("fertig")

    jobs.start("Bir", work)
    for _ in range(3):
        with pytest.raises(Busy, match="Bir"):
            jobs.start("İki", work)
    jobs.dismiss()
    assert jobs.busy  # a running job cannot be hidden
    go.set()
    jobs.wait(10)
    assert done == [1] and jobs.last.messages == ["fertig"] and not jobs.last.failed
    jobs.start("Bozuk", lambda show: 1 / 0)
    jobs.wait(10)
    assert jobs.last.failed and "ZeroDivisionError" in jobs.last.messages[0]
    assert explain(ValueError("neden")) == "neden"


def confirmation(folder):
    from pathlib import Path

    import streamlit as st

    from qlib_bist.dashboard import ui
    from qlib_bist.dashboard.jobs import Tickets
    from qlib_bist.dashboard.workspace import MODES, Workspace

    class Fixed(Tickets):
        def issue(self):
            if "issued" not in st.session_state:
                st.session_state["issued"] = True
                self._open.add("t")
            return "t"

    ui.TICKETS = st.session_state.setdefault("tickets", Fixed())
    ws = Workspace(MODES["demo"], env_file=Path(folder) / "no.env")

    def act(reason, phrase):
        with (Path(folder) / "done.txt").open("a") as stream:
            stream.write(reason + "\n")
        return "yapıldı"

    ui.show_flash(ws)
    ui.ask(ws, "Başlık", "Metin", "Uygula", act, phrase=True, reason=True)


def test_a_dialog_acts_only_after_reason_and_phrase_and_only_once(monkeypatch, tmp_path):
    monkeypatch.setattr(ui, "TICKETS", Tickets())
    done = tmp_path / "done.txt"
    test = AppTest.from_function(confirmation, args=(str(tmp_path),), default_timeout=30).run()
    test.button(key="yes-t").click().run()
    assert "Onay sözcüğü eşleşmiyor" in test.error[0].value and not done.exists()
    test.text_input(key="phrase-t").input("onay").run()
    test.button(key="yes-t").click().run()
    assert test.error and not done.exists()
    test.text_input(key="phrase-t").input(actions.PHRASE).run()
    test.button(key="yes-t").click().run()
    assert "neden" in test.error[0].value and not done.exists()
    test.text_input(key="reason-t").input("deneme").run()
    test.button(key="yes-t").click().run()
    assert done.read_text() == "deneme\n" and test.success[0].value == "yapıldı"
    test.button(key="yes-t").click().run()  # the same dialog once more
    assert done.read_text() == "deneme\n"


def test_the_halt_button_only_opens_a_dialog(monkeypatch, root):
    before = workspace(root).file.read_bytes()
    test = page(monkeypatch, root, "risk")
    test.button(key="risk-halt").click().run()
    assert {"Neden", f"Onaylamak için {actions.PHRASE} yazın"} <= {field.label for field in test.text_input}
    assert "Pozisyonlar satılmaz" in text_of(test) and workspace(root).file.read_bytes() == before


# Risk controls


@pytest.fixture
def small(tmp_path):
    paths = RuntimePaths(tmp_path)
    run_demo(paths, lambda text: None, sessions=3, shares=12)
    return paths


def test_halt_and_release_need_words_and_are_recorded(small):
    ws = workspace(small)

    def state():
        with ws.open() as db:
            shares = db.rows("SELECT * FROM executions ORDER BY id")
            return len(queries.halts(db, "BIST")), len(shares), len(queries.audit(db, limit=500))

    halts, trades, records = state()
    for phrase in ("", "evet", actions.PHRASE.lower()):
        with pytest.raises(PermissionError):
            actions.halt(ws, "neden", phrase)
        with pytest.raises(PermissionError):
            actions.release(ws, ALL, "neden", phrase)
    with pytest.raises(ValueError, match="neden"):
        actions.halt(ws, "  ", actions.PHRASE)
    assert state() == (halts, trades, records)
    assert "satılmadı" in actions.halt(ws, "deneme", actions.PHRASE)
    assert state()[:2] == (halts + 1, trades)  # nothing is sold
    with pytest.raises(ValueError):
        actions.release(ws, "1; DROP TABLE halts", "neden", actions.PHRASE)
    actions.release(ws, ALL, "bitti", actions.PHRASE)
    assert "zaten" in actions.release(ws, ALL, "bitti", actions.PHRASE)
    assert state()[0] == halts and state()[2] == records + 2


# Settings, reports and the bot


def test_settings_are_checked_confirmed_and_kept_apart_per_market(tmp_path):
    ws = workspace(RuntimePaths(tmp_path), "bist")
    ws.folder.mkdir(parents=True)
    (ws.folder / SETTINGS_FILE).write_text('[US]\nkomisyon = 0.004\n\n[telegram]\nmod = "KAPALI"\n', encoding="utf-8")
    entries = {"komisyon": 0.003, "risk": {"profil": "conservative", "azami_hisse": 0.05}}
    with pytest.raises(PermissionError):
        actions.save_settings(ws, entries, "")
    actions.save_settings(ws, entries, actions.PHRASE)
    saved = load_settings(ws.folder)
    assert saved["BIST"].costs.commission == 0.003 and saved["BIST"].risk.max_position == 0.05
    assert saved["US"].costs.commission == 0.004
    text = (ws.folder / SETTINGS_FILE).read_text(encoding="utf-8")
    assert tomllib.loads(text)["telegram"] == {"mod": "KAPALI"} and list(ws.folder.glob("ayarlar-*.toml"))
    smuggled = 'yok"\nkayma = 0.01\n#'  # valid TOML, but not a value that the page offers
    for wrong in (
        {"temel_filtre": smuggled},
        {"komisyon": 5.0},
        {"unknown": 1},
        {"temel_filtre": 'yok"\n[telegram'},
        {"risk": {"azami_hisse": 9.0}},
    ):
        with pytest.raises(ValueError):
            save_market(ws.folder, "BIST", wrong, NOW + timedelta(hours=1))
    assert (ws.folder / SETTINGS_FILE).read_text(encoding="utf-8") == text


def test_a_demo_report_says_that_it_is_invented(small):
    path = actions.make_report(workspace(small))
    assert path.name.startswith("SENTETIK") and "SENTET" in path.read_text(encoding="utf-8")


def test_the_bot_is_started_with_a_fixed_command_and_only_once(monkeypatch, tmp_path):
    started = []

    class Fake:
        def __init__(self, command, **options):
            started.append((command, options))

        def poll(self):
            return 1

    monkeypatch.setattr(process.subprocess, "Popen", Fake)
    ws = workspace(RuntimePaths(tmp_path), "bist")
    with pytest.raises(RuntimeError, match="Bot başlamadı"):
        actions.start_bot(ws, print)
    command, options = started[0]
    assert command[1:] == ("-m", "qlib_bist.paper_trading", "baslat") and "shell" not in options
    assert options["env"]["QLIB_BIST_VAR"] == str(tmp_path)
    with exclusive(ws.folder, "bot"), pytest.raises(AlreadyRunning):
        actions.start_bot(ws, print)
    assert len(started) == 1


def test_an_update_without_a_permitted_source_changes_nothing(tmp_path):
    ws = workspace(RuntimePaths(tmp_path), "bist")
    ws.folder.mkdir(parents=True)
    with pytest.raises(ValueError, match="DATA_UNAVAILABLE"):
        actions.update_data(ws, print)
    for name in ("../../secret", "C:\\Windows", "missing"):
        with pytest.raises(ValueError, match="bulunamadı"):
            actions.choose_data(ws, name, print)


# Uploads and Google Colab


def test_model_files_are_checked_before_anything_is_kept(root, tmp_path):
    ws = workspace(RuntimePaths(tmp_path), "bist")
    content = next((workspace(root).folder / "modeller").glob("ridge-*.json")).read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    pickled = b"\x80\x04\x95rest"
    changed = content.replace(b'"BIST"', b'"US"', 1)
    for bad, value, reason in (
        (content, "0" * 64, "eşleşmiyor"),
        (content, "short", "64 karakter"),
        (changed, digest, "eşleşmiyor"),
        (pickled, hashlib.sha256(pickled).hexdigest(), "model dosyası değil"),
        (b"{}", hashlib.sha256(b"{}").hexdigest(), None),
        (b"{" + b" " * actions.MAX_UPLOAD_BYTES, digest, "büyük"),
    ):
        with pytest.raises(ValueError, match=reason):
            actions.model_upload(ws, bad, value, keep=True)
    assert not ws.base.models.exists() and not list((tmp_path / "gecici").iterdir())
    actions.model_upload(ws, content, digest, keep=False)
    assert not ws.base.models.exists()
    about = actions.model_upload(ws, content, digest.upper(), keep=True)
    assert about["status"] == "UNVALIDATED" and ws.registry.status(about["model_version"]).value == "UNVALIDATED"
    with pytest.raises(ValueError, match="daha önce"):
        actions.model_upload(ws, content, digest, keep=True)


def test_an_imported_model_runs_on_invented_prices_and_changes_nothing(monkeypatch, root, tmp_path):
    ws = workspace(RuntimePaths(tmp_path), "bist")
    content = next((workspace(root).folder / "modeller").glob("ridge-*.json")).read_bytes()
    version = actions.model_upload(ws, content, hashlib.sha256(content).hexdigest(), keep=True)["model_version"]
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    trial = actions.trial(ws, version)
    assert trial.inputs == 28 and sorted(signal.rank for signal in trial.signals) == list(range(1, 41))
    assert {signal.model_status for signal in trial.signals} == {"UNVALIDATED"}
    assert all(signal.symbol.startswith("SYN") and "SYNTHETIC" in signal.evidence for signal in trial.signals)
    for unknown in ("missing", "../registry"):
        with pytest.raises(ValueError, match="bulunamadı"):
            actions.trial(ws, unknown)
    test = page(monkeypatch, ws.base, "laboratuvar", "bist")
    assert "Colab'dan alındı" in text_of(test)
    button(test, "Sentetik veriyle dene").click().run()
    assert not test.exception and not test.error and "SENTETİK DENEME" in text_of(test)
    assert {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == before
    file = ws.base.models / f"{version}.json"
    file.write_bytes(content.replace(b'"BIST"', b'"BISt"', 1))  # changed after the import
    with pytest.raises(ValueError, match="SHA-256"):
        actions.trial(ws, version)


def test_a_data_folder_is_judged_before_it_is_imported(monkeypatch, tmp_path):
    ws = workspace(RuntimePaths(tmp_path), "bist")
    assert "Boş şablon" in actions.make_template(ws)
    with pytest.raises(ValueError, match="zaten var"):
        actions.make_template(ws)
    folder = tmp_path / "datasets" / "bist-verim"
    rows = [path for path in folder.glob("*.csv") if len(path.read_text(encoding="utf-8").splitlines()) != 1]
    assert not rows and "SYN" not in (folder / "dataset.toml").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="provider is empty"):  # nothing can be imported by accident
        actions.judge_data(ws, "bist-verim")
    template = REPOSITORY_ROOT / "docs" / "data" / "template"
    shutil.copytree(template, tmp_path / "datasets" / "ornek")
    test = page(monkeypatch, ws.base, "sistem", "bist")
    next(box for box in test.selectbox if box.label == "Klasör").set_value("ornek").run()
    button(test, "Klasörü denetle").click().run()
    shown = text_of(test)
    assert not test.exception and not test.error
    assert "Veri sentetik" in shown and "Yetersiz" in shown and "Güvenilir nicel araştırma" in shown
    assert not ws.file.exists() and not ws.paths.snapshots.exists()


def test_monitoring_starts_only_with_the_phrase_and_good_data(monkeypatch, tmp_path):
    from test_monitoring import NOW as EVENING
    from test_monitoring import as_real, stored

    from qlib_bist.paper_trading.engine import active_portfolios

    paths = RuntimePaths(tmp_path)
    good = as_real(synthetic_market(24, start=date(2021, 1, 4), seed=5))
    stored(paths, good).close()
    ws = workspace(paths, "bist", now=lambda: EVENING)
    with pytest.raises(PermissionError):
        actions.begin_monitoring(ws, print, "evet")
    with pytest.raises(ValueError, match="izlemeyi-baslat"):
        actions.new_version(ws, "momentum", actions.PHRASE)
    late = page(monkeypatch, paths, "genel-bakis", "bist")  # the real clock: these prices are old
    assert button(late, "Sanal izlemeyi başlat").disabled and "güncel değil" in text_of(late)
    actions.begin_monitoring(ws, print, actions.PHRASE)
    with ws.open() as db:
        assert len(active_portfolios(db, "BIST")) == 6
    with pytest.raises(ValueError, match="zaten"):
        actions.begin_monitoring(ws, print, actions.PHRASE)


def test_the_demo_never_counts(monkeypatch, root):
    shown = text_of(page(monkeypatch, root, "laboratuvar")).replace("\\", "")
    assert "0/126" in shown and "sayılmaz" in shown
    assert "0 / 126 ileriye dönük" in text_of(page(monkeypatch, root, "karsilastirma"))


# Start menu


def answers(*given):
    left = list(given)
    return lambda question: left.pop(0) if left else "0"


def test_the_menu_starts_nothing_without_a_clear_yes(monkeypatch, tmp_path, capsys):
    opened_modes, started = [], []
    monkeypatch.setattr(menu, "open_panel", opened_modes.append)
    monkeypatch.setattr(actions, "start_process", lambda *arguments: started.append(arguments))
    paths = RuntimePaths(tmp_path)
    assert menu.run_menu(answers("", "2", "9", "5", "evet", "6", "0"), paths) == 0
    assert opened_modes == ["bist", "demo"] and not started
    shown = capsys.readouterr().out
    assert "Listeden bir sayı" in shown and "Onay verilmedi" in shown and "zaten çalışmıyor" in shown
    assert "Hiçbir pazarda sanal izleme başlatılmadı" in shown
    assert menu.run_menu(answers("5", menu.YES), paths) == 0 and len(started) == 1
    with exclusive(paths.paper, "bot"):
        assert menu.run_menu(answers("5", "6", "hayır"), paths) == 0
        with Database(paths.paper / "paper.db") as db:
            assert db.control("dur") is None
        assert menu.run_menu(answers("6", menu.YES), paths) == 0
        with Database(paths.paper / "paper.db") as db:
            assert db.control("dur") == "1"
    assert len(started) == 1


def test_the_menu_shows_status_and_survives_errors(monkeypatch, tmp_path, capsys):
    def broken(mode):
        raise OSError("dosya yok")

    monkeypatch.setattr(menu, "open_panel", broken)
    assert menu.run_menu(answers("1", "3"), RuntimePaths(tmp_path)) == 0
    shown = capsys.readouterr().out
    assert "HATA: dosya yok" in shown and "DATA_UNAVAILABLE" in shown

    def closed(question):
        raise EOFError

    assert menu.run_menu(closed, RuntimePaths(tmp_path)) == 0
    with pytest.raises(ValueError):
        process.open_panel("bist & calc")


def test_news_files_are_checked(tmp_path):
    ws = workspace(RuntimePaths(tmp_path), "bist")
    ws.folder.mkdir(parents=True)
    for name, content, source, permission in (
        ("a.exe", b"x", "kaynak", "yazılı izin var"),
        ("a.csv", b"x" * (actions.MAX_UPLOAD_BYTES + 1), "kaynak", "yazılı izin var"),
        ("a.csv", b"title\nx", "", "yazılı izin var"),
        ("a.csv", b"title\nx", "kaynak", "evet"),
    ):
        with pytest.raises(ValueError):
            actions.import_news(ws, name, content, source, permission)
    assert not ws.file.exists()


def test_colab_package_has_code_only_and_real_prices_need_permission(root, tmp_path):
    import zipfile

    ws = workspace(RuntimePaths(tmp_path), "bist")
    made = actions.colab_package(ws, None, None)
    folder = Path(made["folder"])
    package = next(folder.glob("*.zip"))
    assert hashlib.sha256(package.read_bytes()).hexdigest() == made["sha256"] and tmp_path in folder.parents
    names = zipfile.ZipFile(package).namelist()
    assert not [name for name in names if ".env" in name or ".git" in name or name.startswith("var") or "data/" == name]
    for provider in ("Twelve Data", "Example"):
        rows = synthetic_rows()
        rows["provenance"] = [{**row, "provider": provider, "is_synthetic": False} for row in rows["provenance"]]
        save_snapshot(build(rows), ws.paths.snapshots, provider[:3].lower())
    statement = "Written permission of Example Inc., letter of 2026-12-01"
    for name, permission in (("twe", statement), ("exa", None), ("exa", ""), ("../exa", statement)):
        with pytest.raises((ValueError, OSError)):
            actions.colab_package(ws, name, permission)
    assert package.read_bytes() and hashlib.sha256(package.read_bytes()).hexdigest() == made["sha256"]


# Secrets, Telegram and untrusted text


def test_secrets_are_removed_from_texts(tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"TWELVE_DATA_API_KEY={KEY}\nTELEGRAM_CHAT_IDS=987654321, 111222333\n# note=visible\n")
    shown = redact(f"{KEY} 987654321 111222333 {SECRET} apikey=zzz999 visible", env)
    assert "AAsecret" not in redact(f"https://api.telegram.org/bot{SECRET}/send", env)
    assert not re.search(r"invented|98765|11122|AAsecret|zzz999", shown) and "visible" in shown


def test_the_pages_show_only_that_credentials_exist(monkeypatch, root, tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"TELEGRAM_BOT_TOKEN={SECRET}\nTELEGRAM_CHAT_IDS=987654321\nTWELVE_DATA_API_KEY={KEY}\n")
    monkeypatch.setattr(Workspace.__init__, "__kwdefaults__", {**Workspace.__init__.__kwdefaults__, "env_file": env})
    for address in ("bildirimler", "sistem"):
        test = page(monkeypatch, root, address, "bist")
        assert not test.exception and not test.error
        assert not re.search(r"AAsecret|987654321|invented-key", text_of(test))
    assert not button(page(monkeypatch, root, "bildirimler", "bist"), "Deneme mesajı gönder").disabled
    assert button(page(monkeypatch, root, "bildirimler", "demo"), "Deneme mesajı gönder").disabled


def test_a_test_message_needs_the_phrase_and_goes_to_permitted_chats(tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"TELEGRAM_BOT_TOKEN={SECRET}\nTELEGRAM_CHAT_IDS=987654321\n")
    sent = []

    class Sender:
        def __init__(self, credentials):
            pass

        def send(self, chat, text):
            sent.append(chat)

    ws = workspace(RuntimePaths(tmp_path), "bist", env_file=env)
    ws.folder.mkdir(parents=True)
    with pytest.raises(PermissionError):
        actions.send_test(ws, "", sender=Sender)
    assert not sent
    actions.send_test(ws, actions.PHRASE, sender=Sender)
    assert len(sent) == 1 and SECRET.encode() not in ws.file.read_bytes() and b"987654321" not in ws.file.read_bytes()


def test_text_from_outside_cannot_become_markup():
    assert ui.escape("<img src=x onerror=1>") == "&lt;img src=x onerror=1&gt;"
    assert ui.plain("![a](https://x/y.png)").startswith("\\!\\[a\\]\\(https\\:")
    for address in ("javascript:alert(1)", "http://x.com/abc", 'https://x.com/"onclick=1', "https://x y", ""):
        assert ui.link(address, "x") == ""
    assert 'rel="noopener noreferrer"' in ui.link("https://www.tcmb.gov.tr/a?b=1&c=2", "<b>")
    assert guide("[yerel](../a.md) ve [dış](https://a.b)\n## Başlık") == "yerel ve [dış](https://a.b)\n#### Başlık"


def test_no_page_uses_unsafe_html_or_reads_the_environment_file():
    for path in (PACKAGE / "dashboard").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "unsafe_allow" not in text and "components.html" not in text and "eval(" not in text, path
    raw = {
        path.name: text.count("st.html(")
        for path in (PACKAGE / "dashboard").rglob("*.py")
        if "st.html(" in (text := path.read_text(encoding="utf-8"))
    }
    assert raw.keys() == {"ui.py", "news.py"} and raw["news.py"] == 1  # reviewed; both escape every value


# Start


def test_the_panel_listens_on_this_computer_only():
    values = launcher.options(8501)
    assert values["server.address"] == "127.0.0.1" and values["server.enableXsrfProtection"]
    assert values["browser.gatherUsageStats"] is False and values["client.showErrorDetails"] == "none"
    assert values["server.enableStaticServing"] is False and values["server.maxUploadSize"] == 25
    assert "--server.address=127.0.0.1" in launcher.command(8501)
    with pytest.raises(SystemExit):
        launcher.main(["--port", "80"])
    with pytest.raises(SystemExit):
        launcher.main(["--server.address=0.0.0.0"])


def test_the_vulnerable_part_of_pillow_cannot_be_loaded():
    with pytest.raises(ImportError):
        importlib.import_module("PIL.ImageMath")


def test_a_second_panel_is_refused(monkeypatch, tmp_path, capsys):
    from filelock import FileLock

    monkeypatch.setenv("QLIB_BIST_VAR", str(tmp_path))
    with FileLock(tmp_path / "panel.lock"):
        assert launcher.main(["bist"]) == 1
    assert "zaten açık" in capsys.readouterr().out


def test_the_start_file_uses_the_isolated_environment_and_no_rights():
    text = (REPOSITORY_ROOT / "panel.cmd").read_text(encoding="utf-8")
    assert ".venv\\Scripts\\python.exe" in text and "-m qlib_bist.dashboard %*" in text
    assert "-m qlib_bist.dashboard menu" in text
    assert not re.search(r"netsh|runas|schtasks|reg add|0\.0\.0\.0|pip install", text, re.I)


def test_the_core_works_without_the_dashboard():
    found = []
    for path in PACKAGE.rglob("*.py"):
        if "dashboard" in path.relative_to(PACKAGE).parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
            names += [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            found += [(path.name, n) for n in names if {"streamlit", "plotly", "dashboard"} & set(n.split("."))]
    assert found == []


def test_clock_of_the_demo_stands_still(root):
    ws = workspace(root)
    with ws.open() as db:
        assert ws.moment(db) < datetime(2026, 7, 1, tzinfo=timezone.utc) and market_clock("BIST") is ws.clock
