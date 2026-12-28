"""Notifications: off by default, permitted chats only, no secrets in records, no repetition. No message is sent."""

import io
import json
import logging
from datetime import datetime, timedelta

import pytest
import requests

from qlib_bist.config.paths import RuntimePaths
from qlib_bist.news.items import TURKEY
from qlib_bist.news.kap import SYNTHETIC_TERMS
from qlib_bist.notifications import outbox, service
from qlib_bist.notifications.collect import START, collect, pending
from qlib_bist.notifications.outbox import LABEL, Permanent, Temporary, Unclear, compose, deliver, enqueue, history
from qlib_bist.notifications.service import Extras
from qlib_bist.notifications.telegram import (
    Credentials,
    Telegram,
    TelegramSettings,
    read_credentials,
    telegram_settings,
)
from qlib_bist.paper_trading.__main__ import PHRASE, main
from qlib_bist.paper_trading.database import Database, stamp
from qlib_bist.paper_trading.engine import ALL, halt_all, release_halt
from qlib_bist.paper_trading.scheduler import STOP, Runner
from qlib_bist.paper_trading.settings import load_settings

NOW = datetime(2026, 6, 24, 12, 0, tzinfo=TURKEY)
TOKEN = "123456789:" + "A" * 35  # the documented form, not a real one
CHAT = 987654321
ON = TelegramSettings(active=True, dry_run=False)


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "paper" / "paper.db") as opened:
        yield opened


class Phone:
    """Stands in for Telegram and keeps what arrives."""

    def __init__(self, *problems, recipients=(CHAT,)):
        self.recipients, self.problems, self.received = recipients, list(problems), []

    def send(self, chat, text):
        problem = self.problems.pop(0) if self.problems else None
        if problem:
            raise problem
        self.received.append((chat, text))


def put(db, key="a", kind="RISK", now=NOW, **options):
    return enqueue(db, now, kind, key, compose(kind, ["metin"]), **{"dry_run": False, **options})


def run(db, phone, now=NOW):
    pauses = []
    return deliver(db, phone, lambda: now, sleep=pauses.append), pauses


def statuses(db):
    return [(row["status"], [d["status"] for d in row["deliveries"]]) for row in reversed(history(db))]


# Settings and credentials


def test_off_by_default_and_dry_run_when_switched_on(db, tmp_path, monkeypatch):
    monkeypatch.setattr(service, "Telegram", lambda *_: pytest.fail("Telegram must not be used"))
    assert telegram_settings({}).mode == "KAPALI" and telegram_settings({"etkin": True}).mode == "DENEME"
    assert TelegramSettings().mode == "KAPALI" and TelegramSettings(active=True).mode == "DENEME"
    extras = Extras(db, tmp_path / "paper", lambda: NOW, sources=[], env_file=tmp_path / ".env")
    halt_all(db, "deneme", NOW)
    assert extras.run() == [] and history(db) == [] and db.control(START) is None
    (tmp_path / "paper" / "ayarlar.toml").write_text("[telegram]\netkin = true\n", encoding="utf-8")
    assert extras.run() == []  # older events are not reported
    db.run("UPDATE halts SET since = ?", [stamp(NOW + timedelta(minutes=1))])
    extras.now = lambda: NOW + timedelta(minutes=2)
    assert "deneme modu" in extras.run()[0]
    assert statuses(db) == [("DENEME", [])]
    assert deliver(db, Phone(), extras.now) == 0  # a dry run is never sent later


def test_wrong_settings_are_named_but_not_repeated():
    with pytest.raises(ValueError, match="token") as error:
        telegram_settings({"token": TOKEN})
    assert TOKEN not in str(error.value)
    for wrong in ({"etkin": "evet"}, {"turler": ["EMIR"]}, {"takip": ["x y"]}):
        with pytest.raises(ValueError):
            telegram_settings(wrong)


def test_credentials_come_from_the_env_file(tmp_path, monkeypatch):
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_IDS"):
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    with pytest.raises(ValueError, match="TELEGRAM_BOT_TOKEN"):
        read_credentials(env)
    env.write_text(f"TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_CHAT_IDS={CHAT}, 5\n")
    found = read_credentials(env)
    assert found == Credentials(TOKEN, (CHAT, 5)) and TOKEN not in repr(found) and str(CHAT) not in repr(found)
    env.write_text(f"TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_CHAT_IDS=-100123\n")  # a group
    with pytest.raises(ValueError, match="grup"):
        read_credentials(env)
    env.write_text("TELEGRAM_BOT_TOKEN=almost-a-secret\n")
    with pytest.raises(ValueError) as error:
        read_credentials(env)
    assert "almost" not in str(error.value)


# Telegram


class Session:
    def __init__(self, status=200, content=None, problem=None):
        self.status_code, self.problem, self.requests = status, problem, []
        self.content = json.dumps({"ok": True, "result": {}} if content is None else content).encode()
        self.raw = self

    def post(self, url, **options):
        self.requests.append((url, options))
        if self.problem:
            raise self.problem
        self._stream = io.BytesIO(self.content)
        return self

    def read(self, size, decode_content):
        return self._stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def telegram(**options):
    session = Session(**options)
    return Telegram(Credentials(TOKEN, (CHAT,)), session=session), session


def test_only_permitted_chats_and_plain_text():
    sender, session = telegram()
    with pytest.raises(Permanent, match="izin listesinde"):
        sender.send(CHAT + 1, "x")
    assert session.requests == []
    sender.send(CHAT, "<b>*metin*</b>")
    ((url, options),) = session.requests
    assert url.startswith("https://api.telegram.org/bot") and options["allow_redirects"] is False and options["timeout"]
    values = options["json"]
    assert values == {"chat_id": CHAT, "text": "<b>*metin*</b>", "link_preview_options": {"is_disabled": True}}


@pytest.mark.parametrize(
    "options, kind, message",
    [
        ({"status": 429, "content": {"ok": False, "parameters": {"retry_after": 77}}}, Temporary, "hız sınırı"),
        ({"status": 502, "content": {"ok": False}}, Temporary, "502"),
        ({"status": 401, "content": {"ok": False, "description": TOKEN}}, Permanent, "anahtar geçersiz"),
        ({"status": 403, "content": {"ok": False}}, Permanent, "sohbet başlatılmamış"),
        ({"content": ["x"]}, Unclear, "okunamadı"),
        ({"problem": requests.ConnectTimeout(TOKEN)}, Temporary, "bağlanılamadı"),
        ({"problem": requests.ReadTimeout(TOKEN)}, Unclear, "gitmiş olabilir"),
        ({"problem": requests.ConnectionError(f"/bot{TOKEN}/ refused")}, Temporary, "ulaşılamadı"),
        ({"problem": requests.ConnectionError(f"/bot{TOKEN}/ Connection aborted")}, Unclear, "koptu"),
        ({"problem": RuntimeError(TOKEN)}, Unclear, "RuntimeError"),
    ],
)
def test_problems_are_sorted_and_never_contain_the_token(options, kind, message):
    sender, _ = telegram(**options)
    with pytest.raises(kind, match=message) as error:
        sender.send(CHAT, "x")
    assert TOKEN not in str(error.value) and error.value.__suppress_context__
    if options.get("status") == 429:
        assert error.value.after == 77


def test_the_token_is_not_logged(caplog):
    logger = logging.getLogger("urllib3.connectionpool")
    before = logger.level
    try:
        with caplog.at_level(logging.DEBUG):
            logger.setLevel(logging.DEBUG)
            telegram()
            logger.debug("POST /bot%s/sendMessage", TOKEN)  # what the library does for every request
        assert TOKEN not in caplog.text
    finally:
        logger.setLevel(before)


def test_finding_the_own_chat_ignores_groups_and_texts():
    chats = [{"type": "private", "id": 5}, {"type": "group", "id": -7}, {"type": "private", "id": 5}, {}]
    updates = [{"message": {"chat": chat, "text": "/sat THYAO"}} for chat in chats]
    sender, _ = telegram(content={"ok": True, "result": [*updates, None]})
    assert sender.waiting_chats() == [5]


# Outbox


def test_messages_are_sent_once(db):
    phone = Phone()
    assert put(db) and not put(db)
    assert run(db, phone)[0] == 1 and run(db, phone)[0] == 0
    ((chat, text),) = phone.received
    assert chat == CHAT and LABEL in text and statuses(db) == [("TAMAM", ["GONDERILDI"])]
    assert str(CHAT) not in json.dumps(history(db))
    with pytest.raises(ValueError, match="label"):
        enqueue(db, NOW, "RISK", "b", "etiketsiz", dry_run=False)


def test_attempts_wait_and_end(db):
    put(db)
    phone, now = Phone(Temporary("hız sınırı", 600), *[Temporary("yok")] * 3), NOW
    run(db, phone, now)
    assert statuses(db) == [("BEKLIYOR", ["TEKRAR"])]
    run(db, phone, now + timedelta(seconds=599))
    assert len(phone.problems) == 3  # the pause that the service asked for
    for _ in range(3):
        now += timedelta(hours=3)
        run(db, phone, now)
    assert run(db, phone, now + timedelta(hours=6))[0] == 1  # fifth attempt
    put(db, "b", now=now)
    run(db, Phone(Permanent("engelli")), now)
    assert statuses(db)[1] == ("BASARISIZ", ["BASARISIZ"])


@pytest.mark.parametrize("cut", ["unclear answer", "program killed"])
def test_uncertain_messages_are_not_repeated_unless_urgent(db, cut):
    put(db, "a"), put(db, "b", kind="ACIL_DURDURMA")
    if cut == "unclear answer":
        run(db, Phone(Unclear("?"), Unclear("?")))
    else:
        for _ in range(2):
            with pytest.raises(KeyboardInterrupt):
                db.run("UPDATE notifications SET kind = 'RISK' WHERE dedupe_key = 'a'")
                run(db, Phone(KeyboardInterrupt()))
            db.run("UPDATE deliveries SET next_at = ''")
            if len(db.rows("SELECT * FROM deliveries")) == 1:  # the urgent one was first; now the other
                db.add("deliveries", notification_id=1, recipient=outbox.recipient_name(CHAT), status="GONDERILIYOR",
                       attempts=1, next_at="", detail="", updated_at=stamp(NOW))  # fmt: skip
    phone = Phone()
    run(db, phone, NOW + timedelta(minutes=30))
    assert [text.split("\n")[0] for _, text in phone.received] == ["🛑 ACİL DURDURMA"]
    assert {row["dedupe_key"]: row["deliveries"][0]["status"] for row in history(db)} == {
        "a": "BELIRSIZ",
        "b": "GONDERILDI",
    }


def test_limits_order_and_expiry(db):
    for number in range(60):
        put(db, str(number))
    put(db, "halt", kind="ACIL_DURDURMA")
    phone = Phone()
    sent, pauses = run(db, phone)
    assert sent == outbox.MAX_PER_RUN and phone.received[0][1].startswith("🛑") and min(pauses) >= 1
    for minute in range(1, 10):
        run(db, phone, NOW + timedelta(minutes=minute))
    assert len(phone.received) == outbox.MAX_PER_DAY
    put(db, "halt 2", kind="ACIL_DURDURMA")
    assert run(db, phone, NOW + timedelta(minutes=11))[0] == 1  # not held back by the limit of the day
    run(db, phone, NOW + timedelta(hours=25))
    assert {status for status, _ in statuses(db)} <= {"TAMAM", "SURESI_GECTI"}
    assert len(phone.received) == outbox.MAX_PER_DAY + 1  # what is too old is not sent


def test_an_unreachable_service_is_asked_once_per_run(db):
    for number in range(5):
        put(db, str(number))
    phone = Phone(*[Temporary("yok")] * 5)
    run(db, phone)
    assert len(phone.problems) == 4


def test_every_permitted_chat_gets_its_own_copy(db):
    put(db)
    phone = Phone(None, Temporary("yok"), recipients=(1, 2))
    run(db, phone)
    assert [chat for chat, _ in phone.received] == [1] and statuses(db)[0][0] == "BEKLIYOR"
    run(db, phone, NOW + timedelta(hours=1))
    assert [chat for chat, _ in phone.received] == [1, 2] and statuses(db)[0][0] == "TAMAM"


def test_long_texts_are_cut():
    assert len(compose("DUYURU", ["x" * 10_000])) <= 4096


# Contents


def test_events_become_messages(db):
    db.set_control(START, stamp(NOW - timedelta(hours=1)))
    halt_all(db, "Kullanıcı durdurdu", NOW)
    session = "2026-06-24"
    for job, status, detail in (("dongu", "HATA", "ValueError: x"), ("veri", "BEKLIYOR", "DATA_UNAVAILABLE: yok")):
        db.add("job_runs", job=job, market="BIST", session=session, status=status, attempts=1, started_at=stamp(NOW),
               finished_at=stamp(NOW), detail=detail)  # fmt: skip
    assert collect(db, NOW, ON) == 3  # one message for the halt, one for the failed job, one for the missing data
    assert collect(db, NOW, ON) == 0
    texts = {row["kind"]: row["text"] for row in history(db)}
    assert set(texts) == {"ACIL_DURDURMA", "HATA", "VERI"} and all(LABEL in text for text in texts.values())
    assert "Kullanıcı durdurdu" in texts["ACIL_DURDURMA"]
    db.run("UPDATE job_runs SET session = '2026-06-25' WHERE job = 'veri'")
    assert collect(db, NOW, ON) == 0  # the missing data of BIST are mentioned once a week
    release_halt(db, ALL, "İncelendi", NOW)
    assert collect(db, NOW, ON) == 1 and "İncelendi" in history(db)[0]["text"]
    only = TelegramSettings(active=True, dry_run=False, kinds=("HATA",))
    assert [kind for kind, _, _ in pending(db, NOW, NOW - timedelta(hours=1), only)] == ["HATA"]


def test_summaries_signals_and_company_news(tmp_path):
    from qlib_bist.news.companies import Directory
    from qlib_bist.news.items import make_item
    from qlib_bist.news.store import save

    paths = RuntimePaths(tmp_path)
    assert main(["demo", "--seans", "2"], paths=paths) == 0
    with Database(paths.paper / "demo" / "paper" / "paper.db") as db:
        session = db.one("SELECT max(session) AS s FROM valuations")["s"]
        moment = datetime.fromisoformat(db.one("SELECT max(recorded_at) AS t FROM valuations")["t"])
        for job in ("rapor", "haftalik"):
            db.add("job_runs", job=job, market="BIST", session=session, status="TAMAMLANDI", attempts=1,
                   started_at=stamp(moment), finished_at=stamp(moment), detail="")  # fmt: skip
        held = db.one("SELECT instrument FROM positions ORDER BY instrument")["instrument"]
        news = [("Net kâr arttı", (held,)), ("Net kâr azaldı", ("SYNX",)), ("Toplantı tarihi", (held,)),
                ("Politika faizi sabit tutuldu", ())]  # fmt: skip
        items = [
            make_item(source="Test", kind="HABER", title=t, published_at=moment, now=moment, authorisation="Testler için",
                      codes=codes, is_synthetic=True)
            for t, codes in news
        ]  # fmt: skip
        save(db, items, Directory({}), "BIST", moment)
        found = [m for m in pending(db, moment, moment - timedelta(days=2), ON) if "SENTETİK KAP" not in m[2]]
    by_kind = {}
    for kind, _, text in found:
        by_kind.setdefault(kind, []).append(text)
        assert LABEL in text
    assert len(by_kind["GUNLUK_OZET"]) == len(by_kind["HAFTALIK"]) == 1 and "SENTETİK VERİ" in by_kind["GUNLUK_OZET"][0]
    assert all("UNVALIDATED" in text and "kanıtlanmadı" in text for text in by_kind["SINYAL"])
    subjects = " ".join(by_kind["DUYURU"])
    assert "Net kâr arttı" in subjects and "Politika faizi" in subjects  # held shares and general decisions
    assert "azaldı" not in subjects and "Toplantı" not in subjects


# Next to the bot


class Exploding:
    name, terms = "Patlayan", SYNTHETIC_TERMS

    def fetch(self, now):
        raise MemoryError("news are broken")


def test_failing_extras_do_not_stop_the_bot(db, tmp_path):
    folder = tmp_path / "paper"
    (folder / "ayarlar.toml").write_text("[telegram]\netkin = true\ndeneme = false\n", encoding="utf-8")
    runner = Runner(db, RuntimePaths(tmp_path), load_settings(folder), now=lambda: NOW)
    extras = Extras(db, folder, lambda: NOW, sources=[Exploding()], env_file=tmp_path / "missing.env")
    shown, rounds = [], []

    def after():
        rounds.append(1)
        if len(rounds) == 3:
            db.set_control(STOP, "1")
        if len(rounds) == 2:
            raise RuntimeError("extras are broken")
        return extras.run(force=True)

    broken = Extras(db, folder, lambda: NOW, sources=[], sender=object())  # any kind of error stays inside
    assert broken.run() and "çalışmadı" in broken.run()[0]
    runner.run_forever(shown.append, sleep=lambda _: None, extras=after)
    assert len(rounds) == 3
    assert any("[haber] Patlayan: MemoryError" in text for text in shown)
    assert any("[bildirim] çalışmadı" in text and "TELEGRAM_BOT_TOKEN" in text for text in shown)
    assert {row["job"] for row in db.rows("SELECT job FROM job_runs WHERE market = 'BIST'")} >= {"veri", "dongu"}


def test_commands(tmp_path, capsys, monkeypatch):
    from qlib_bist.intelligence import commands

    monkeypatch.setattr(commands.ResearchCommands, "env_file", tmp_path / ".env")
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_IDS"):
        monkeypatch.delenv(name, raising=False)
    sent = []
    monkeypatch.setattr(commands.Telegram, "send", lambda self, chat, text: sent.append((chat, text)))
    command = lambda *words: main(list(words), paths=RuntimePaths(tmp_path), now=lambda: NOW)  # noqa: E731
    assert command("telegram-kontrol") == 1 and command("telegram-test", "--onay", PHRASE) == 1
    (tmp_path / ".env").write_text(f"TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_CHAT_IDS={CHAT}\n")
    assert command("telegram-kontrol") == 0
    assert command("telegram-test", "--onay", "evet") == 1 and sent == []
    assert command("telegram-test", "--onay", PHRASE) == 0 and [chat for chat, _ in sent] == [CHAT]
    assert command("acil-durdur", "--neden", "deneme") == 0
    assert command("bildirim-onizle") == 0 and command("bildirimler") == 0
    captured = capsys.readouterr()
    assert "ACİL DURDURMA" in captured.out and "Hiçbir şey gönderilmedi" in captured.out
    assert TOKEN not in captured.out + captured.err and str(CHAT) not in captured.out + captured.err
    assert len(sent) == 1
