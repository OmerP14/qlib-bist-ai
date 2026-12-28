"""Stock reports: separate parts, honest gaps, no influence of news, no knowledge of the future. Invented data only."""

import json
from datetime import date, timedelta

import pytest

from qlib_bist.config.paths import RuntimePaths
from qlib_bist.intelligence import report as module
from qlib_bist.intelligence.report import CLASSES, INSUFFICIENT_DATA, NO_SIGNAL, analyse_stock, to_text
from qlib_bist.news.companies import Directory
from qlib_bist.news.items import make_item
from qlib_bist.news.kap import SYNTHETIC_TERMS, KapProvider, SyntheticKap
from qlib_bist.news.service import refresh
from qlib_bist.news.store import save
from qlib_bist.paper_trading import strategies
from qlib_bist.paper_trading.__main__ import main

from test_paper_engine import CLOCK, DAYS, Bot, data, scaled  # noqa: F401


@pytest.fixture
def bot(tmp_path, data, monkeypatch):  # noqa: F811
    monkeypatch.setattr(strategies, "MIN_TRAINING_SESSIONS", 50)
    (tmp_path / "modeller").mkdir()
    bot = Bot(tmp_path, data)
    yield bot
    bot.db.close()


def run_models(bot, *names):
    folder = bot.folder
    bot.folder = folder / "modeller"
    for name in names:
        bot.open(DAYS[0], name)
    bot.cycle(DAYS[0]), bot.cycle(DAYS[1])
    bot.folder = folder


def stock(bot, symbol="SYN003", day=DAYS[1], context=True):
    return analyse_stock(
        bot.db,
        CLOCK,
        bot.context(day) if context is True else context,
        symbol,
        bot.moment(day),
        settings=bot.settings,
        folder=bot.folder,
        registry=bot.registry,
    )


def tell(bot, title, *codes, day=DAYS[1], before=timedelta(hours=1)):
    now = bot.moment(day)
    entry = make_item(source="Test", kind="KAP", title=title, published_at=now - before, now=now, codes=codes,
                      authorisation="Testler için", external_id=f"{title}{codes}", is_synthetic=True)  # fmt: skip
    save(bot.db, [entry], Directory({}), "BIST", now)


def test_without_prices_news_are_still_shown(bot):
    tell(bot, "Şirket aleyhine dava açıldı", "THYAO")
    found = stock(bot, "THYAO", context=None)
    assert found.classification == INSUFFICIENT_DATA and "DATA_UNAVAILABLE" in found.reason
    assert found.technical == {} and found.models == [] and len(found.news) == 1
    assert found.sentiment == {"OLUMLU": 0, "NOTR": 0, "OLUMSUZ": 1} and any("dava" in text for text in found.risks)
    assert any("teknik" in text for text in found.missing)


def test_without_a_model_there_is_no_signal(bot):
    bot.open(DAYS[0], "momentum")
    found = stock(bot)
    assert found.classification == NO_SIGNAL and found.models == [] and found.technical["close"] > 0


def test_classes_come_from_the_models_only(bot):
    run_models(bot, "ridge")
    before = {code: stock(bot, code) for code in ("SYN003", "SYN010", "SYN017")}
    for code in before:
        for number in range(5):
            tell(bot, f"Fabrikada yangın çıktı, iflas kararı verildi {number}", code)
    after = {code: stock(bot, code) for code in before}
    for code, first in before.items():
        assert after[code].classification == first.classification == first.models[0]["classification"]
        assert after[code].models == first.models and after[code].sentiment["OLUMSUZ"] == 5
        assert first.models[0]["model_status"] == "UNVALIDATED" and "/126" in first.models[0]["evidence"]
        assert any("UNVALIDATED" in text for text in first.risks)


def test_disagreeing_models_give_no_signal(bot):
    run_models(bot, "ridge")
    same = stock(bot).models[0]
    for other, expected in (("BUY", "BUY"), ("SELL", NO_SIGNAL)):
        models = [{**same, "classification": "BUY"}, {**same, "classification": other}]
        assert module._classify(None, models)[0] == expected
    troubled = {**same, "data_quality": "prices are 9 days old"}
    assert module._classify(None, [troubled])[0] == INSUFFICIENT_DATA


def test_data_problems_prevent_a_classification(bot, data):  # noqa: F811
    run_models(bot, "ridge")
    assert stock(bot, "SYN999").classification == INSUFFICIENT_DATA
    bot.data = scaled(data, "SYN003", DAYS[1], 0.5)
    found = stock(bot)
    assert found.classification == INSUFFICIENT_DATA and any("SYN003" in text for text in found.data_quality)


def test_a_report_knows_only_its_own_time(bot):
    run_models(bot, "ridge")
    early = stock(bot, day=DAYS[1]).to_dict()
    tell(bot, "Net kâr arttı", "SYN003", day=DAYS[5], before=timedelta(days=4))  # published before, collected later
    bot.cycle(DAYS[2])
    again = stock(bot, day=DAYS[1]).to_dict()
    assert again["news"] == early["news"] == [] and again["technical"] == early["technical"]
    assert again["price_session"] == str(DAYS[1])
    assert len(stock(bot, day=DAYS[5]).news) == 1


def test_the_interface_is_stable(bot):
    run_models(bot, "ridge", "al_ve_tut")
    held = bot.db.one("SELECT instrument FROM positions")["instrument"]
    found = stock(bot, held)
    values = json.loads(json.dumps(found.to_dict()))
    assert set(values) == {
        "symbol", "market", "created_at", "price_session", "classification", "reason", "technical", "fundamental",
        "models", "news", "sentiment", "portfolio", "data_quality", "risks", "missing", "disclaimer", "schema",
    }  # fmt: skip
    assert values["schema"] == 1 and values["classification"] in CLASSES and values["portfolio"][0]["weight"] > 0
    assert not any("score" in name or "confidence" in name for name in values)
    text = to_text(found)
    assert "yatırım tavsiyesi değildir" in text and "SENTETİK VERİ" in text


def test_news_do_not_change_the_portfolios(tmp_path, data):  # noqa: F811
    """The same history with and without news on the held shares."""
    histories = []
    for with_news in (False, True):
        folder = tmp_path / str(with_news)
        folder.mkdir()
        own = Bot(folder, data)
        for name in ("momentum", "esit_agirlik"):
            own.open(DAYS[0], name)
        for day in DAYS[:8]:
            if with_news:
                kap = KapProvider(SyntheticKap([f"SYN{n:03d}" for n in range(24)]), SYNTHETIC_TERMS, is_synthetic=True)
                refresh(own.db, [kap], Directory({}), lambda: own.moment(day), force=True)
            own.cycle(day)
        histories.append(own.db.rows("SELECT portfolio_id, session, value, settled_cash FROM valuations"))
        assert bool(own.count("news")) == with_news
        own.db.close()
    assert len(histories[0]) == 16 and histories[0] == histories[1]


def test_commands(tmp_path, capsys):
    paths = RuntimePaths(tmp_path)
    now = CLOCK.ready_at(date(2026, 6, 24))
    (tmp_path / "haber.csv").write_text(
        "tarih,baslik\n2026-06-24 09:00,Aselsan yeni sipariş aldı\nyarın,x\n", encoding="utf-8"
    )
    command = lambda *words: main(list(words), paths=paths, now=lambda: now)  # noqa: E731
    assert command("haber-al", str(tmp_path / "haber.csv"), "--kaynak", "Notlar", "--izin", "Kendi notlarım") == 0
    assert command("haber-guncelle") == 0 and command("haber-durum") == 0
    assert command("haberler", "--hisse", "asels") == 0 and command("duygu-raporu") == 0
    assert command("duygu-raporu", "--olcum") == 0 and command("sirket-analiz", "ASELS") == 0
    output = capsys.readouterr().out
    for text in ("1 yeni haber", "2. kayıt alınmadı", "yeni sözleşme, olumlu", "ASELS: olumlu 1", "INSUFFICIENT_DATA",
                 "KAP: DATA_UNAVAILABLE", "uydurma örnek", "24.06.2026 09:00"):  # fmt: skip
        assert text.lower() in output.lower(), text
    for words in (("haberler",), ("duygu-raporu",), ("haber-durum",), ("sirket-analiz", "ASELS")):
        assert command(*words, "--json") == 0
        json.loads(capsys.readouterr().out)
