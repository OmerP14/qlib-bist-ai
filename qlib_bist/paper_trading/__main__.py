"""Command line of the paper-trading bot, in Turkish: ``.\\bot.cmd yardim``."""

import argparse
import json
import logging
import sys
from datetime import date, datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from qlib_bist.config.defaults import MARKET_DEFAULTS
from qlib_bist.config.paths import REPOSITORY_ROOT, RuntimePaths
from qlib_bist.intelligence.commands import ResearchCommands, register
from qlib_bist.models.governance import ModelRegistry, Requirements

from . import scheduler
from .database import Database, restore
from .demo import DATABASE, demo_paths, run_demo
from .engine import ALL, active_portfolios, create_portfolio, halt_all, market_clock, release_halt
from .market import DATA_UNAVAILABLE, DataUnavailable, confirmation, latest_snapshot
from .monitoring import require_started, start, started
from .readiness import check_folder, summary
from .reports import STATUS_TITLES, number, outlook, percent, prospective
from .settings import load_settings
from .strategies import BY_NAME, RULES_VERSION, digest, freeze
from .updates import add_source, source_of, update

PHRASE = "ONAYLIYORUM"


def _arguments() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bot", description="BIST öncelikli sanal portföy botu. Gerçek emir göndermez, gerçek para kullanmaz."
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="KOMUT", title="komutlar")

    def add(name: str, text: str, *, market: bool = False, demo: bool = False) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text, description=text)
        if market:
            command.add_argument("--pazar", choices=list(MARKET_DEFAULTS), help="yalnızca bu pazar")
        if demo:
            command.add_argument("--demo", action="store_true", help="sentetik demo portföylerini göster")
        return command

    add("yardim", "komut listesini gösterir")
    add("baslat", "botu başlatır; pencere açık kaldıkça çalışır")
    add("durdur", "çalışan botu güvenle durdurur")
    add("durum", "piyasa, veri, bot ve portföy durumunu gösterir", demo=True)
    add("calistir", "zamanı gelmiş günlük işleri bir kez elle çalıştırır", market=True)
    add("bakiye", "portföylerin nakit ve değerini gösterir", market=True, demo=True)
    add("pozisyonlar", "açık sanal pozisyonları gösterir", market=True, demo=True)
    for name, text in (
        ("emirler", "önerilen sanal emirleri gösterir"),
        ("reddedilenler", "reddedilen emirleri nedenleriyle gösterir"),
        ("islemler", "gerçekleşen sanal işlemleri gösterir"),
        ("risk", "risk olaylarını gösterir"),
    ):
        add(name, text, market=True, demo=True).add_argument("--adet", type=int, default=30, help="satır sayısı")
    add("modeller", "strateji sürümlerini ve model durumlarını gösterir", market=True, demo=True)
    add("degerlendirme", "tüm strateji sürümlerinin ileriye dönük izleme sonuçları", market=True, demo=True)
    report = add("rapor", "rapor üretir ve ekrana yazar", market=True, demo=True)
    length = report.add_mutually_exclusive_group()
    length.add_argument("--haftalik", dest="tur", action="store_const", const="haftalik", help="haftalık rapor")
    length.add_argument("--aylik", dest="tur", action="store_const", const="aylik", help="aylık rapor")
    report.set_defaults(tur="gunluk")
    begin = add("izlemeyi-baslat", "sanal portföyleri açar ve 126 seanslık sayacı başlatır; yazılı onay ister")
    begin.add_argument("pazar", choices=list(MARKET_DEFAULTS))
    begin.add_argument("--onay", help=f"sorulmadan onaylamak için {PHRASE}")
    folder = add("veri-kontrol", "bir veri klasörünü içe aktarmadan denetler ve neye yettiğini söyler")
    folder.add_argument("klasor", type=Path)
    source = add("veri-al", "izinli veri klasörünü pazarın kaynağı yapar ve içe aktarır")
    source.add_argument("klasor", type=Path)
    add("veri-guncelle", "kayıtlı kaynaktan yeni veriyi alır", market=True)
    confirm = add("veri-onayla", "olağandışı bir fiyatı veya eksik seansı incelediğinizi kaydeder")
    confirm.add_argument("pazar", choices=list(MARKET_DEFAULTS))
    confirm.add_argument("tarih", type=date.fromisoformat, help="YYYY-AA-GG")
    confirm.add_argument("hisse", nargs="?", default="", help="boş bırakılırsa seansın tamamı")
    confirm.add_argument("--neden", required=True)
    add("acil-durdur", "tüm portföyleri durdurur ve bekleyen emirleri iptal eder").add_argument(
        "--neden", required=True
    )
    release = add("durdurmayi-kaldir", "acil durdurmayı kaldırır; yazılı onay ister")
    release.add_argument("--portfoy", type=int, help="yalnızca bu numaralı portföyün durdurması")
    release.add_argument("--neden", required=True)
    release.add_argument("--onay", help=f"sorulmadan onaylamak için {PHRASE}")
    version = add("yeni-surum", "stratejiyi güncel ayarlarla sıfırdan başlatır; eski kayıtlar saklanır")
    version.add_argument("pazar", choices=list(MARKET_DEFAULTS))
    version.add_argument("strateji", choices=list(BY_NAME))
    register(add)
    add("yedekle", "veritabanını yedekler")
    back = add("geri-yukle", "bir yedeği geri yükler; mevcut dosya saklanır")
    back.add_argument("dosya", type=Path)
    back.add_argument("--onay", help=f"sorulmadan onaylamak için {PHRASE}")
    add("dogrula", "veritabanını ve dondurulmuş ayarları denetler", demo=True)
    demo = add("demo", "uydurma fiyatlarla çevrimdışı deneme yapar")
    demo.add_argument("--seans", type=int, default=45)
    package = add("colab-paketi", "Google Colab için yüklenecek klasörü hazırlar")
    package.add_argument("--veri", help="izinli veri setinin adı (isteğe bağlı)")
    package.add_argument("--izin", help="verinin bulutta işlenmesine izin veren belge")
    return parser


class _App(ResearchCommands):
    def __init__(self, options: argparse.Namespace, paths: RuntimePaths, now: Callable[[], datetime]) -> None:
        self.options, self.now = options, now
        self.demo = bool(getattr(options, "demo", False))
        self.paths = demo_paths(paths) if self.demo else paths
        self.folder = self.paths.paper

    @property
    def markets(self) -> List[str]:
        chosen = getattr(self.options, "pazar", None)
        return [chosen] if chosen else list(MARKET_DEFAULTS)

    def open(self) -> Database:
        return Database(self.folder / DATABASE, create=not self.demo)

    def runner(self, db: Database) -> scheduler.Runner:
        return scheduler.Runner(db, self.paths, load_settings(self.folder), now=self.now)

    def approved(self, question: str) -> bool:
        given = self.options.onay
        if given is None:
            print(f"{question}\nOnaylamak için {PHRASE} yazın:")
            try:
                given = input("> ")
            except EOFError:
                given = ""
        if given.strip() == PHRASE:
            return True
        print("Onay verilmedi; hiçbir şey değişmedi.")
        return False

    # Commands. Each returns the exit code.

    def yardim(self) -> int:
        _arguments().print_help()
        return 0

    def baslat(self) -> int:
        self.folder.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(self.folder / "bot.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logging.getLogger("qlib_bist").addHandler(handler)
        with self.open() as db:
            print("Bot çalışıyor. Bu pencereyi açık bırakın. Durdurmak için Ctrl+C veya: .\\bot.cmd durdur")
            self.runner(db).run_forever(
                lambda text: print(f"{datetime.now():%d.%m.%Y %H:%M} {text}", flush=True), extras=self.extras(db).run
            )
        print("Bot durdu.")
        return 0

    def durdur(self) -> int:
        if not scheduler.is_running(self.folder):
            print("Bot zaten çalışmıyor.")
            return 0
        with self.open() as db:
            db.set_control(scheduler.STOP, "1")
        print("Durdurma isteği gönderildi. Bot, süren işi bitirip en geç bir dakika içinde kapanır.")
        return 0

    def durum(self) -> int:
        now = self.now()
        with self.open() as db:
            if self.demo:
                print("SENTETİK DEMO")
            else:
                print(f"Bot: {'çalışıyor' if scheduler.is_running(self.folder) else 'çalışmıyor'}")
            for halt in db.rows("SELECT * FROM halts"):
                scope = "tüm portföyler" if halt["scope"] == ALL else f"portföy {halt['scope']}"
                print(f"ACİL DURDURMA ({scope}): {halt['reason']}")
            for market in self.markets:
                clock, entry = market_clock(market), latest_snapshot(db, market)
                newest = clock.latest_ready(now)
                print(f"\n{market}: piyasa {clock.status(now)}; son tamamlanan seans {newest}")
                if entry is None:
                    print(f"  Veri: {DATA_UNAVAILABLE} (izinli fiyat verisi yok; işlem yapılmaz)")
                    continue
                last = date.fromisoformat(entry["last_session"])
                behind = max(0, clock.between(last, newest))
                print(f"  Veri: son seans {last}, {'güncel' if not behind else f'{behind} seans geride'}")
                rows = active_portfolios(db, market)
                waiting = db.one(
                    """SELECT count(*) AS n FROM orders o JOIN portfolios p ON p.id = o.portfolio_id
                       WHERE p.market = ? AND o.status = 'BEKLIYOR'""",
                    [market],
                )
                begun = started(db, market)
                print(f"  Sanal izleme: {begun['at'][:10] + ' tarihinde başlatıldı' if begun else 'başlatılmadı'}")
                print(f"  Portföy: {len(rows)}; bekleyen sanal emir: {waiting['n'] if waiting else 0}")
                self._changed_settings(rows, market)
                for job in db.rows(
                    "SELECT * FROM job_runs WHERE market = ? ORDER BY started_at DESC LIMIT 4", [market]
                ):
                    title = scheduler.JOB_TITLES[job["job"]]
                    print(f"  {job['session']} {title}: {job['status']} {job['detail'][:300]}")
        return 0

    def _changed_settings(self, rows: Sequence[Dict], market: str) -> None:
        settings = load_settings(self.folder)[market]
        for row in rows:
            current = freeze(BY_NAME[row["name"]], settings, row["model_version"], row["model_sha256"])
            if digest(current) != row["config_sha256"]:
                print(f"  {row['name']}: ayarlar değişmiş; uygulamak için .\\bot.cmd yeni-surum {market} {row['name']}")

    def calistir(self) -> int:
        with self.open() as db:
            messages = self.runner(db).run_once(manual=True, markets=self.markets)
            messages += self.extras(db).run()
        print("\n".join(messages) or "Yapılacak iş yok; son seansın işleri tamamlanmış.")
        return 0

    def bakiye(self) -> int:
        with self.open() as db:
            for market in self.markets:
                rows = active_portfolios(db, market)
                if not rows:
                    print(f"{market}: portföy yok.")
                for row in rows:
                    last = db.one(
                        "SELECT * FROM valuations WHERE portfolio_id = ? ORDER BY session DESC LIMIT 1", [row["id"]]
                    )
                    value = last["value"] if last else row["capital"]
                    due = db.one(
                        """SELECT total(amount) AS t FROM pending_cash
                           WHERE portfolio_id = ? AND settled_session IS NULL""",
                        [row["id"]],
                    )
                    change = percent(value / row["capital"] - 1)
                    print(
                        f"[{row['id']}] {market} {BY_NAME[row['name']].title}: değer {number(value)} {row['currency']}, "
                        f"nakit {number(row['settled_cash'])}, takasta {number(due['t'] if due else 0)}, "
                        f"sanal K/Z {change} ({last['session'] if last else 'henüz değerlenmedi'})"
                    )
        print("Tutarlar sanaldır. TRY ve USD portföyleri birbirine eklenmez.")
        return 0

    def _list(self, query: str, limit: Optional[int], line: Callable[[Dict], str], empty: str) -> int:
        with self.open() as db:
            marks = ", ".join("?" * len(self.markets))
            values = [*self.markets, *([limit] if limit is not None else [])]
            rows = db.rows(query.replace("$MARKETS", marks) + (" LIMIT ?" if limit is not None else ""), values)
        print("\n".join(line(row) for row in rows) or empty)
        return 0

    def pozisyonlar(self) -> int:
        return self._list(
            """SELECT q.*, p.market, p.currency, v.name FROM positions q JOIN portfolios p ON p.id = q.portfolio_id
               JOIN strategy_versions v ON v.id = p.strategy_version_id
               WHERE p.closed_at IS NULL AND p.market IN ($MARKETS) ORDER BY p.id, q.instrument""",
            None,
            lambda r: f"[{r['portfolio_id']}] {r['market']} {BY_NAME[r['name']].title}: {r['instrument']} "
            f"{number(r['shares'], 0)} adet, ortalama maliyet {number(r['average_cost'])} {r['currency']}",
            "Açık pozisyon yok.",
        )

    def _orders(self, condition: str, empty: str) -> int:
        return self._list(
            f"""SELECT o.*, p.market, v.name FROM orders o JOIN portfolios p ON p.id = o.portfolio_id
                JOIN strategy_versions v ON v.id = p.strategy_version_id
                WHERE p.market IN ($MARKETS) {condition} ORDER BY o.id DESC""",
            self.options.adet,
            lambda r: f"{r['target_session']} {r['market']} {BY_NAME[r['name']].title}: {r['explanation']} "
            f"[{STATUS_TITLES[r['status']]}{'; ' + r['result'] if r['result'] else ''}]",
            empty,
        )

    def emirler(self) -> int:
        return self._orders("", "Emir yok.")

    def reddedilenler(self) -> int:
        return self._orders("AND o.outcome = 'REJECTED'", "Reddedilen emir yok.")

    def islemler(self) -> int:
        return self._list(
            """SELECT t.*, p.market, p.currency, v.name FROM transactions t JOIN portfolios p ON p.id = t.portfolio_id
               JOIN strategy_versions v ON v.id = p.strategy_version_id WHERE p.market IN ($MARKETS)
               ORDER BY t.id DESC""",
            self.options.adet,
            lambda r: f"{r['session']} {r['market']} {BY_NAME[r['name']].title}: {r['kind']} {r['instrument'] or ''} "
            f"{number(r['shares'], 0)} adet, fiyat {number(r['price'])}, nakit {number(r['amount'])} {r['currency']}",
            "Sanal işlem yok.",
        )

    def risk(self) -> int:
        with self.open() as db:
            rows = db.rows(
                "SELECT e.*, p.market FROM risk_events e LEFT JOIN portfolios p ON p.id = e.portfolio_id ORDER BY e.id DESC"
            )
        rows = [row for row in rows if row["market"] is None or row["market"] in self.markets][: self.options.adet]
        for row in rows:
            scope = f"portföy {row['portfolio_id']}" if row["portfolio_id"] else "tüm portföyler"
            print(f"{row['session'] or row['recorded_at'][:10]} {scope}: {row['message']}")
        if not rows:
            print("Risk olayı yok.")
        return 0

    def modeller(self) -> int:
        registry = ModelRegistry(self.paths.models / "registry.jsonl")
        with self.open() as db:
            rows = [row for row in active_portfolios(db) if row["market"] in self.markets]
        for row in rows:
            text = f"[{row['id']}] {row['market']} {BY_NAME[row['name']].title}, sürüm {row['version']}"
            text += f", izleme başlangıcı {row['evaluation_start']}, ayar özeti {row['config_sha256'][:12]}"
            if row["model_version"]:
                text += f"\n    model {row['model_version']}: {registry.status(row['model_version']).value}"
            print(text)
        print("UNVALIDATED modeller yalnızca araştırma içindir." if rows else "Strateji sürümü yok.")
        return 0

    def degerlendirme(self) -> int:
        """Show every version, also closed ones, so that no result disappears."""
        with self.open() as db:
            runner = self.runner(db)
            for market in self.markets:
                try:
                    context = runner.context(market, self.now())
                except DataUnavailable:
                    context = None
                rows = db.rows(
                    """SELECT p.*, v.name, v.version, v.model_version, v.evaluation_start FROM portfolios p
                       JOIN strategy_versions v ON v.id = p.strategy_version_id WHERE p.market = ? ORDER BY p.id""",
                    [market],
                )
                for row in rows:
                    state = "kapatıldı" if row["closed_at"] else "izleniyor"
                    result = prospective(
                        db, row, context, self.folder / "modeller", now=None if self.demo else self.now()
                    )
                    print(f"[{row['id']}] {market} {BY_NAME[row['name']].title}, sürüm {row['version']} ({state})")
                    print(f"    {outlook(result)}")
                if not rows:
                    print(f"{market}: strateji sürümü yok.")
        print("Hiçbir model kendiliğinden doğrulanmış sayılmaz.")
        return 0

    def rapor(self) -> int:
        with self.open() as db:
            runner = self.runner(db)
            for market in self.markets:
                if self.demo and not active_portfolios(db, market):
                    continue
                path = Path(runner.report(market, kind=self.options.tur))
                print(path.read_text(encoding="utf-8"))
                print(f"Kaydedildi: {path}\n")
        return 0

    def izlemeyi_baslat(self) -> int:
        market = self.options.pazar
        with self.open() as db, scheduler.exclusive(self.folder, "is"):
            begun = started(db, market)
            if begun:
                print(f"{market} izlemesi zaten {begun['at'][:10]} tarihinde başlatıldı.")
                return 0
            question = (
                f"{market} için altı sanal portföy açılacak ve {Requirements().forward_sessions} seanslık sayaç başlayacak. "
                "Para sanaldır, emir gönderilmez."
            )
            if not self.approved(question):
                return 1
            runner, now = self.runner(db), self.now()
            for message in start(
                db,
                runner.settings[market],
                runner.context(market, now),
                now,
                models=self.folder / "modeller",
                registry=runner.registry,
            ):
                print(message)
        print("İzleme başladı. Günlük işler için botu açık tutun: .\\bot.cmd baslat")
        return 0

    def veri_kontrol(self) -> int:
        result, details = check_folder(self.options.klasor)
        print("\n".join(summary(result)))
        print(f"Dışarıda bırakılacak hatalı satır: {details['left_out']}. Hiçbir şey kaydedilmedi.")
        return 0

    def veri_al(self) -> int:
        with self.open() as db, scheduler.exclusive(self.folder, "is"):
            market = add_source(db, self.options.klasor, self.now())
            if (source_of(db, market) or {}).get("kind") == "twelve_data":
                print("Fiyatlar kendi Twelve Data anahtarınızla indirilecek; ilk sefer 10 dakikayı aşabilir.")
            print(update(db, market_clock(market), self.now(), self.paths))
        return 0

    def veri_guncelle(self) -> int:
        with self.open() as db, scheduler.exclusive(self.folder, "is"):
            for market in self.markets:
                if source_of(db, market) is None:
                    print(f"{market}: {DATA_UNAVAILABLE}; izinli veri kaynağı yok.")
                else:
                    print(update(db, market_clock(market), self.now(), self.paths))
        return 0

    def veri_onayla(self) -> int:
        o = self.options
        market_clock(o.pazar).session(o.tarih)
        with self.open() as db, db.transaction():
            db.set_control(confirmation(o.pazar, o.tarih, o.hisse), o.neden)
            detail = {"market": o.pazar, "session": str(o.tarih), "instrument": o.hisse, "reason": o.neden}
            db.audit(self.now(), "kullanıcı", "veri onayı", detail)
        print("Onay kaydedildi. Fiyatlar değiştirilmedi. Devam etmek için: .\\bot.cmd calistir")
        return 0

    def acil_durdur(self) -> int:
        with self.open() as db:
            count = halt_all(db, self.options.neden, self.now())
            print(f"Tüm portföyler durduruldu; {count} bekleyen emir iptal edildi. Pozisyonlar satılmadı.")
            for message in self.extras(db).notify():
                print(message)
        return 0

    def durdurmayi_kaldir(self) -> int:
        scope = str(self.options.portfoy) if self.options.portfoy else ALL
        with self.open() as db:
            halt = db.one("SELECT * FROM halts WHERE scope = ?", [scope])
            if halt is None:
                print("Bu kapsamda etkin bir durdurma yok. Portföy durdurmaları için --portfoy NUMARA kullanın.")
                return 1
            if not self.approved(f"Durdurma nedeni: {halt['reason']}\nYeni sanal emirlere yeniden izin verilecek."):
                return 1
            release_halt(db, scope, self.options.neden, self.now())
        print("Durdurma kaldırıldı. Düşüş sınırı hâlâ aşılıyorsa portföy yeniden durur; o durumda yeni-surum gerekir.")
        return 0

    def yeni_surum(self) -> int:
        market, strategy = self.options.pazar, BY_NAME[self.options.strateji]
        with self.open() as db, scheduler.exclusive(self.folder, "is"):
            require_started(db, market)
            runner = self.runner(db)
            create_portfolio(
                db,
                strategy,
                runner.settings[market],
                runner.context(market, self.now()),
                self.now(),
                models=self.folder / "modeller",
                registry=runner.registry,
            )
        print(f"{market} / {strategy.title}: yeni sürüm başlangıç sermayesiyle açıldı. Eski sonuçlar ayrı saklanıyor.")
        return 0

    def yedekle(self) -> int:
        with self.open() as db:
            path = db.backup(self.folder / "yedekler" / f"paper-{self.now():%Y%m%d-%H%M%S}.db")
        print(f"Yedek: {path}")
        return 0

    def geri_yukle(self) -> int:
        if not self.approved("Mevcut veritabanı yedekle değiştirilecek; bugünkü hâli ayrı bir dosyada saklanacak."):
            return 1
        with scheduler.exclusive(self.folder, "bot"), scheduler.exclusive(self.folder, "is"):
            kept = restore(self.options.dosya, self.folder / DATABASE, self.now())
        print(f"Yedek geri yüklendi. Önceki dosya: {kept}")
        return 0

    def dogrula(self) -> int:
        with self.open() as db:
            problems = db.check()
            for row in active_portfolios(db):
                config = json.loads(row["config"])
                if digest(config) != row["config_sha256"] or config["rules"] != RULES_VERSION:
                    problems.append(f"portföy {row['id']}: dondurulmuş ayarlar uyuşmuyor")
        print("\n".join(problems) or "Sorun bulunmadı.")
        return 1 if problems else 0

    def demo_calistir(self) -> int:
        print(f"Rapor: {run_demo(self.paths, print, sessions=self.options.seans)}")
        print("Ayrıntılar için: .\\bot.cmd durum --demo, .\\bot.cmd bakiye --demo, .\\bot.cmd rapor --demo")
        return 0

    def colab_paketi(self) -> int:
        from qlib_bist.colab.archives import prepare_upload

        if (self.options.veri is None) != (self.options.izin is None):
            print("--veri ve --izin birlikte verilmelidir.")
            return 2
        folder = self.paths.colab / "yukle"
        digest = prepare_upload(
            REPOSITORY_ROOT,
            folder,
            snapshots=self.paths.snapshots,
            data=self.options.veri,
            permission=self.options.izin,
        )
        print(f"Hazır: {folder}\nSHA-256: {digest}\nBu klasörde iki dosya var; adımlar docs\\colab\\kurulum.md içinde.")
        return 0


def main(
    arguments: Optional[Sequence[str]] = None,
    *,
    paths: RuntimePaths = RuntimePaths(),
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> int:
    """Run one command. Expected problems are shown as one line, without a traceback."""
    options = _arguments().parse_args(arguments)
    app = _App(options, paths, now)
    name = "demo_calistir" if options.command == "demo" else options.command.replace("-", "_")
    try:
        return getattr(app, name)()
    except (OSError, ValueError, RuntimeError) as problem:
        print(f"HATA: {problem}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    sys.exit(main())
