"""Turkish commands for news, stock reports and notifications; part of ``qlib_bist.paper_trading.__main__``."""

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from qlib_bist.config.defaults import MARKET_DEFAULTS, PRIMARY_MARKET
from qlib_bist.config.paths import REPOSITORY_ROOT, RuntimePaths
from qlib_bist.data import load_snapshot
from qlib_bist.models.governance import ModelRegistry
from qlib_bist.news.classify import EVENTS, RULES, SENTIMENTS
from qlib_bist.news.companies import read_directory
from qlib_bist.news.evaluation import compare
from qlib_bist.news.files import read_file
from qlib_bist.news.items import local_time
from qlib_bist.news.kap import MKK_TERMS
from qlib_bist.news.service import news_settings, source_states
from qlib_bist.news.store import known_news, save, sentiment_table
from qlib_bist.notifications.collect import pending
from qlib_bist.notifications.outbox import KINDS, MAX_PER_DAY, compose, history
from qlib_bist.notifications.service import Extras
from qlib_bist.notifications.telegram import Telegram, read_chats, read_credentials, telegram_settings
from qlib_bist.paper_trading.database import Database
from qlib_bist.paper_trading.engine import market_clock
from qlib_bist.paper_trading.market import DataUnavailable, latest_snapshot
from qlib_bist.paper_trading.scheduler import Runner
from qlib_bist.paper_trading.settings import load_settings, read_extra

from .report import analyse_stock, to_text


def register(add: Callable[..., argparse.ArgumentParser]) -> None:
    """Add the commands to the parser of the bot."""

    def structured(command: argparse.ArgumentParser) -> argparse.ArgumentParser:
        command.add_argument("--json", action="store_true", help="programlar için yapılandırılmış çıktı")
        return command

    structured(add("haber-durum", "haber kaynaklarının ve KAP bağlantısının durumunu gösterir", demo=True))
    source = add("haber-al", "izinli bir haber dosyasını (CSV veya JSONL) içe aktarır")
    source.add_argument("dosya", type=Path)
    source.add_argument("--kaynak", required=True, help="yayıncının adı")
    source.add_argument("--izin", required=True, help="kullanmanıza izin veren koşul veya belge")
    source.add_argument("--pazar", choices=list(MARKET_DEFAULTS), default=PRIMARY_MARKET)
    add("haber-guncelle", "ayarlardaki haber kaynaklarını şimdi okur")
    for name, text in (
        ("haberler", "son haber ve bildirimleri gösterir"),
        ("duygu-raporu", "şirket başına haber sayısı ve duygu dağılımı"),
    ):
        command = structured(add(name, text, market=True, demo=True))
        command.add_argument("--gun", type=int, default=30, help="kaç günlük haber")
        if name == "haberler":
            command.add_argument("--hisse", type=str.upper)
            command.add_argument("--adet", type=int, default=20)
        else:
            command.add_argument("--olcum", action="store_true", help="kuralların etiketli örneklerdeki başarısı")
    stock = structured(add("sirket-analiz", "bir hisse için açıklamalı araştırma raporu", demo=True))
    stock.add_argument("hisse", type=str.upper)
    stock.add_argument("--pazar", choices=list(MARKET_DEFAULTS), default=PRIMARY_MARKET)
    check = add("telegram-kontrol", "Telegram ayarlarını denetler; seçenek verilmezse internete çıkmaz")
    check.add_argument("--baglan", action="store_true", help="anahtarı Telegram'a sorar")
    check.add_argument("--sohbet-bul", action="store_true", help="bota yazan kişisel sohbetlerin numaralarını gösterir")
    test = add("telegram-test", "izinli sohbetlere tek bir deneme mesajı gönderir; yazılı onay ister")
    test.add_argument("--onay", help="sorulmadan onaylamak için onay sözcüğü")
    add("bildirim-onizle", "bugün gönderilecek mesajları gösterir; hiçbir şey göndermez", demo=True)
    structured(add("bildirimler", "bildirim geçmişini gösterir")).add_argument("--adet", type=int, default=20)


class ResearchCommands:
    """Mixed into the application class, which provides the attributes below."""

    options: argparse.Namespace
    paths: RuntimePaths
    folder: Path
    demo: bool
    now: Callable[[], datetime]
    markets: List[str]
    open: Callable[[], Database]
    runner: Callable[[Database], Runner]
    approved: Callable[[str], bool]
    env_file: Path = REPOSITORY_ROOT / ".env"

    def names(self, db: Database, market: str) -> Dict[str, str]:
        """Return the company names of the registered data set, if there is one."""
        entry = latest_snapshot(db, market)
        if entry is None:
            return {}
        table = load_snapshot(self.paths.snapshots, entry["name"]).instruments.to_pandas()
        return {row.instrument_id: row.name or "" for row in table[table["kind"] == "share"].itertuples(index=False)}

    def extras(self, db: Database) -> Extras:
        try:
            names = self.names(db, PRIMARY_MARKET)
        except (OSError, ValueError):
            names = {}  # the bot itself reports damaged data; news work without it
        return Extras(db, self.folder, self.now, names=names, env_file=self.env_file)

    def moment(self, db: Database, market: str = PRIMARY_MARKET) -> datetime:
        """Return the present, or for the demo the end of its last invented day."""
        entry = latest_snapshot(db, market) if self.demo else None
        if entry is None:
            return self.now()
        clock = market_clock(market)
        row = db.one("SELECT max(session) AS s FROM valuations")
        last = next((s.day for s in clock.sessions if row and str(s.day) == row["s"]), None)
        return clock.ready_at(last) + timedelta(minutes=5) if last else self.now()

    def _print(self, value: Any) -> int:
        print(json.dumps(value, ensure_ascii=False, indent=2, default=str))
        return 0

    def haber_durum(self) -> int:
        settings = news_settings(read_extra(self.folder, "haber"))
        with self.open() as db:
            states = source_states(db)
            row = db.one("SELECT count(*) AS n, max(published_at) AS last FROM news WHERE duplicate_of IS NULL")
        configured = [*(["TCMB"] if settings.tcmb else []), *(terms.provider for terms, _ in settings.feeds)]
        kap = {"status": "DATA_UNAVAILABLE", "reason": f"MKK API koşulları doğrulanmadı ({MKK_TERMS.terms_url})"}
        if self.options.json:
            return self._print({"configured": configured, "sources": states, "kap": kap, "stored": row, "rules": RULES})
        print(f"Açık kaynaklar: {', '.join(configured) or 'yok (haber toplama kapalı)'}")
        for state in states:
            print(
                f"  {state['source']}: {state['status']}, {state['detail']} (son deneme {local_time(state['checked_at'])})"
            )
        print(f"KAP: {kap['status']} – {kap['reason']}")
        print(
            f"Kayıtlı haber: {row['n'] if row else 0}; en yenisi {local_time(row['last']) if row and row['last'] else 'yok'}"
        )
        return 0

    def haber_al(self) -> int:
        o, now = self.options, self.now()
        items, problems = read_file(o.dosya, source=o.kaynak, authorisation=o.izin, now=now)
        with self.open() as db:
            directory = read_directory(o.pazar, self.folder, self.names(db, o.pazar))
            counts = save(db, items, directory, o.pazar, now)
            db.audit(now, "kullanıcı", "haber içe aktarma", {"source": o.kaynak, "permission": o.izin, **counts})
        print(f"{counts['new']} yeni haber, {counts['copies']} kopya, {counts['known']} zaten kayıtlı.")
        for text in problems[:20]:
            print(f"  {text}")
        if len(problems) > 20:
            print(f"  ... ve {len(problems) - 20} kayıt daha alınmadı")
        return 0

    def haber_guncelle(self) -> int:
        with self.open() as db:
            messages = self.extras(db).news(force=True)
        print("\n".join(messages) or "Açık haber kaynağı yok. Ayarlar: docs\\paper-trading\\haberler.md")
        return 0

    def haberler(self) -> int:
        o, found = self.options, []
        with self.open() as db:
            for market in self.markets:
                now = self.moment(db, market)
                found += known_news(db, market, now, instrument=o.hisse, days=o.gun, limit=max(1, o.adet))
        if o.json:
            return self._print(found)
        for row in found:
            codes = ", ".join(row["instruments"]) or "şirket eşleşmedi"
            print(f"{local_time(row['published_at'])} [{codes}] {row['title']}")
            label = f"{EVENTS[row['event']]}, {SENTIMENTS[row['sentiment']]}"
            print(f"    {label} · {row['source']}{' · ' + row['url'] if row['url'] else ''}")
        print("Sınıflar kural tabanlıdır ve yanılabilir." if found else "Bu dönemde kayıtlı haber yok.")
        return 0

    def duygu_raporu(self) -> int:
        o = self.options
        if o.olcum:
            result = compare()
            if o.json:
                return self._print({"rules": RULES, "result": result})
            print("Uydurma örneklerin ayrılmış test bölümünde ölçüldü; gerçek haber başarısını göstermez.")
            for field, title in (("event", "Olay sınıfı"), ("sentiment", "Duygu")):
                for method, q in result[field].items():
                    low, high = (f"%{100 * x:.0f}" for x in q["interval"])  # type: ignore[union-attr, attr-defined]
                    print(f"{title}, {method}: doğru %{100 * q['accuracy']:.0f} ({low}–{high}), {q['examples']} örnek")  # type: ignore[operator]
            return 0
        with self.open() as db:
            tables = {m: sentiment_table(db, m, self.moment(db, m), days=o.gun) for m in self.markets}
        if o.json:
            return self._print(tables)
        for market, table in tables.items():
            print(f"{market}: son {o.gun} gün" + ("" if table else ", şirketle eşleşen haber yok"))
            for row in table:
                events = ", ".join(f"{EVENTS[name]} {count}" for name, count in row["events"].items())
                print(
                    f"  {row['instrument']}: olumlu {row['OLUMLU']}, nötr {row['NOTR']}, olumsuz {row['OLUMSUZ']} ({events})"
                )
        print("Sayımdır, fiyat tahmini değildir. Kuralların başarısı: .\\bot.cmd duygu-raporu --olcum")
        return 0

    def sirket_analiz(self) -> int:
        o = self.options
        with self.open() as db:
            now = self.moment(db, o.pazar)
            try:
                context = self.runner(db).context(o.pazar, now)
            except DataUnavailable:
                context = None
            report = analyse_stock(
                db,
                market_clock(o.pazar),
                context,
                o.hisse,
                now,
                settings=load_settings(self.folder)[o.pazar],
                folder=self.folder,
                registry=ModelRegistry(self.paths.models / "registry.jsonl"),
            )
        if o.json:
            return self._print(report.to_dict())
        print(to_text(report))
        return 0

    def telegram_kontrol(self) -> int:
        settings = telegram_settings(read_extra(self.folder, "telegram"))
        modes = {"KAPALI": "kapalı", "DENEME": "deneme (gönderim yok)", "ACIK": "AÇIK"}
        print(f"Bildirimler: {modes[settings.mode]}; türler: {', '.join(settings.kinds)}")
        problem: Optional[str] = None
        try:
            credentials = read_credentials(self.env_file)
        except ValueError as error:
            problem = str(error)
        if problem:
            print(problem)
            return 1
        print(f"Anahtar: var (gösterilmez). İzinli sohbet sayısı: {len(read_chats(self.env_file))}")
        if self.options.baglan:
            print(f"Telegram yanıtı: bot adı @{Telegram(credentials).name()}")
        if self.options.sohbet_bul:
            chats = Telegram(credentials).waiting_chats()
            print("Bota son 24 saatte yazan kişisel sohbetler (yalnızca kendinizinkini .env dosyasına yazın):")
            print(
                "\n".join(f"  {chat}" for chat in chats) or "  yok; Telegram'da botunuza /start yazıp yeniden deneyin"
            )
        return 0

    def telegram_test(self) -> int:
        credentials = read_credentials(self.env_file)
        if not credentials.chats:
            print("TELEGRAM_CHAT_IDS boş; izinli sohbet yok.")
            return 1
        if not self.approved(
            f"Telegram üzerinden {len(credentials.chats)} izinli sohbete bir deneme mesajı gönderilecek."
        ):
            return 1
        sender = Telegram(credentials)
        for chat in credentials.chats:
            sender.send(chat, compose("GUNLUK_OZET", ["Bu bir deneme mesajıdır."]))
        print("Deneme mesajı gönderildi.")
        return 0

    def bildirim_onizle(self) -> int:
        settings = telegram_settings(read_extra(self.folder, "telegram"))
        with self.open() as db:
            now = self.moment(db)
            messages = pending(db, now, now - timedelta(days=1), settings)
        for _, _, text in messages:
            print(f"{text}\n{'-' * 40}")
        print(f"Son 24 saat için {len(messages)} mesaj (günde en fazla {MAX_PER_DAY}). Hiçbir şey gönderilmedi.")
        return 0

    def bildirimler(self) -> int:
        with self.open() as db:
            rows = history(db, self.options.adet)
        if self.options.json:
            return self._print(rows)
        for row in rows:
            states = ", ".join(d["status"] + (f" ({d['detail']})" if d["detail"] else "") for d in row["deliveries"])
            print(
                f"{local_time(row['created_at'])} {KINDS[row['kind']][0]} [{row['status']}{'; ' + states if states else ''}]"
            )
        if not rows:
            print("Bildirim kaydı yok.")
        return 0
