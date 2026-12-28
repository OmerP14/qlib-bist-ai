"""What the buttons do. The rules are the same as on the command line, and checked here, not only on the page."""

import hashlib
import re
import secrets
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from qlib_bist.colab.archives import DataPermissionError, prepare_upload
from qlib_bist.config.paths import REPOSITORY_ROOT
from qlib_bist.data.importer import DESCRIPTION_FILE, IMPORTABLE, csv_columns
from qlib_bist.models.__main__ import check_file, import_file
from qlib_bist.models.portable import MAX_FILE_BYTES
from qlib_bist.models.trial import Trial, try_model
from qlib_bist.news.companies import read_directory
from qlib_bist.news.files import read_file
from qlib_bist.news.store import save
from qlib_bist.notifications.outbox import compose
from qlib_bist.notifications.telegram import Telegram, read_credentials
from qlib_bist.paper_trading import scheduler
from qlib_bist.paper_trading.demo import run_demo
from qlib_bist.paper_trading.engine import ALL, create_portfolio, halt_all, market_clock, release_halt
from qlib_bist.paper_trading.market import DATA_UNAVAILABLE
from qlib_bist.paper_trading.monitoring import require_started, start, started
from qlib_bist.paper_trading.readiness import Readiness, check_folder
from qlib_bist.paper_trading.settings import load_settings, save_market
from qlib_bist.paper_trading.strategies import BY_NAME
from qlib_bist.paper_trading.updates import add_source, source_of, update
from qlib_bist.security import resolve_inside

from .process import start_bot as start_process
from .workspace import DEMO_LOCK, Workspace

PHRASE = "ONAYLIYORUM"
MAX_UPLOAD_BYTES = 25 * 1024**2
NEWS_FILES = (".csv", ".jsonl")
Show = Callable[[str], None]


class NotConfirmed(PermissionError):
    """The user did not confirm."""


def _confirmed(phrase: str) -> None:
    if phrase.strip() != PHRASE:
        raise NotConfirmed(f"Onay verilmedi; hiçbir şey değişmedi. Onaylamak için {PHRASE} yazın.")


def _reason(text: str) -> str:
    if len(text.strip()) < 3:
        raise ValueError("Bir neden yazın.")
    return text.strip()[:500]


def _real(ws: Workspace) -> None:
    if ws.demo:
        raise ValueError("Demo modunda kullanılamaz; demo gerçek kayıtlardan ayrıdır.")


# The bot and its daily work


def start_bot(ws: Workspace, show: Show) -> None:
    _real(ws)
    start_process(ws.base.root, ws.folder, ws.now())
    show("Bot çalışıyor. Panel kapansa da sürer; durdurmak için Botu durdur düğmesini kullanın.")


def stop_bot(ws: Workspace) -> str:
    _real(ws)
    if not scheduler.is_running(ws.folder):
        return "Bot zaten çalışmıyor."
    with ws.write() as db:
        db.set_control(scheduler.STOP, "1")
    return "Durdurma isteği gönderildi. Bot, süren işi bitirip en geç bir dakika içinde kapanır."


def run_cycle(ws: Workspace, show: Show) -> None:
    """Do the due jobs of the market once. A finished session is never processed twice."""
    _real(ws)
    with ws.write() as db:
        messages = ws.runner(db).run_once(manual=True, markets=[ws.market])
        for message in messages:
            show(message)
        for message in ws.extras(db).run():
            show(message)
    if not messages:
        show("Yapılacak iş yok; son seansın işleri tamamlanmış.")


def update_data(ws: Workspace, show: Show) -> None:
    _real(ws)
    with ws.write() as db, scheduler.exclusive(ws.folder, "is"):
        if source_of(db, ws.market) is None:
            raise ValueError(f"{ws.market}: {DATA_UNAVAILABLE}. Önce izinli bir veri kaynağı tanımlayın.")
        show(update(db, ws.clock, ws.now(), ws.paths))


def data_folders(ws: Workspace) -> List[str]:
    """Return the prepared folders in ``var/datasets``, the only place that the page offers."""
    root = ws.base.root / "datasets"
    return sorted(path.parent.name for path in root.glob(f"*/{DESCRIPTION_FILE}"))


def judge_data(ws: Workspace, name: str) -> Tuple[Readiness, Dict[str, Any]]:
    """Say what a folder in ``var/datasets`` is good enough for. Nothing is saved."""
    _real(ws)
    if name not in data_folders(ws):
        raise ValueError("Bu klasör bulunamadı.")
    return check_folder(resolve_inside(name, ws.base.root / "datasets"))


def make_template(ws: Workspace) -> str:
    """Write an empty data folder: column names without rows, so that no example can be taken for real data."""
    _real(ws)
    folder = ws.base.root / "datasets" / f"{ws.market.lower()}-verim"
    if folder.exists():
        raise ValueError(f"{folder} zaten var; dokunulmadı.")
    folder.mkdir(parents=True)
    for name in IMPORTABLE:
        if name != "trading_calendar":
            (folder / f"{name}.csv").write_text(",".join(csv_columns(name)) + "\n", encoding="utf-8")
    (folder / DESCRIPTION_FILE).write_text(_DESCRIPTION.format(market=ws.market), encoding="utf-8")
    return f"Boş şablon hazır: {folder}"


def begin_monitoring(ws: Workspace, show: Show, phrase: str) -> None:
    """Open the paper portfolios and start the count of prospective sessions."""
    _real(ws)
    _confirmed(phrase)
    with ws.write() as db, scheduler.exclusive(ws.folder, "is"):
        if started(db, ws.market):
            raise ValueError("Bu pazarın izlemesi zaten başlatılmış.")
        runner, now = ws.runner(db), ws.now()
        context = runner.context(ws.market, now)
        models = ws.folder / "modeller"
        show("Veri denetleniyor ve modeller eğitiliyor.")
        for message in start(db, runner.settings[ws.market], context, now, models=models, registry=runner.registry):
            show(message)
    show("İzleme başladı. Seansların sayılması için botu her gün çalışır durumda tutun.")


def choose_data(ws: Workspace, name: str, show: Show) -> None:
    """Make a folder in ``var/datasets`` the source of its market and import it."""
    _real(ws)
    if name not in data_folders(ws):
        raise ValueError("Bu klasör bulunamadı.")
    folder = resolve_inside(name, ws.base.root / "datasets")
    with ws.write() as db, scheduler.exclusive(ws.folder, "is"):
        market = add_source(db, folder, ws.now())
        show(f"{market} kaynağı kaydedildi: {name}")
        if (source_of(db, market) or {}).get("kind") == "twelve_data":
            show("Fiyatlar kendi Twelve Data anahtarınızla indiriliyor; ilk sefer 10 dakikayı aşabilir.")
        show(update(db, market_clock(market), ws.now(), ws.paths))


def make_report(ws: Workspace, *, kind: str = "gunluk") -> Path:
    with ws.write() as db:
        return Path(ws.runner(db).report(ws.market, kind=kind))


def back_up(ws: Workspace) -> str:
    _real(ws)
    with ws.write() as db:
        path = db.backup(ws.folder / "yedekler" / f"paper-{ws.now():%Y%m%d-%H%M%S}.db")
    return f"Yedek alındı: {path.name}"


def make_demo(ws: Workspace, show: Show) -> None:
    """Build the demonstration again. Only its own folder is replaced."""
    with DEMO_LOCK:
        run_demo(ws.base, show, sessions=60)


_DESCRIPTION = """# Verinin kimden, nasıl ve hangi izinle alındığını yazın. Boş bırakılan alanla içe aktarma yapılmaz.
# Sütunların açıklaması: docs/data/import.md

market = "{market}"
provider = ""                      # veriyi yayımlayan kurum
source = ""                        # dosyanın adı veya adresi
retrieved_at = 2000-01-01T00:00:00+03:00  # aldığınız tarih ve saat
authorisation = ""                 # saklama ve kullanma izninizin dayanağı
redistribution_allowed = false
is_synthetic = false

# Dosyadaki ilk ve son gün. BIST için 2018 ile 2027, ABD için 2008 ile 2027 arası desteklenir.
[builtin_calendar]
start = 2018-01-02
end = 2026-12-31
"""


# Risk


def halt(ws: Workspace, reason: str, phrase: str) -> str:
    """Stop every portfolio of this database. Positions are kept; nothing is sold."""
    _confirmed(phrase)
    with ws.write() as db:
        count = halt_all(db, _reason(reason), ws.moment(db))
        messages = [] if ws.demo else ws.extras(db).notify()
    text = f"Tüm portföyler durduruldu; {count} bekleyen sanal emir iptal edildi. Pozisyonlar satılmadı."
    return " ".join([text, *messages])


def release(ws: Workspace, scope: str, reason: str, phrase: str) -> str:
    _confirmed(phrase)
    if scope != ALL and not re.fullmatch(r"\d{1,9}", scope):
        raise ValueError("Geçersiz kapsam")
    with ws.write() as db:
        if not release_halt(db, scope, _reason(reason), ws.moment(db)):
            return "Bu durdurma zaten kaldırılmış."
    return "Durdurma kaldırıldı ve kaydedildi. Düşüş sınırı hâlâ aşılıyorsa portföy yeniden durur."


def new_version(ws: Workspace, strategy: str, phrase: str) -> str:
    """Start a strategy again with the current settings. The old results are kept."""
    _real(ws)
    _confirmed(phrase)
    chosen = BY_NAME[strategy]
    with ws.write() as db, scheduler.exclusive(ws.folder, "is"):
        require_started(db, ws.market)
        runner, now = ws.runner(db), ws.now()
        create_portfolio(
            db,
            chosen,
            runner.settings[ws.market],
            runner.context(ws.market, now),
            now,
            models=ws.folder / "modeller",
            registry=runner.registry,
        )
    return f"{chosen.title}: yeni sürüm başlangıç sermayesiyle açıldı. Eski sonuçlar ayrı saklanıyor."


def save_settings(ws: Workspace, entries: Mapping[str, Any], phrase: str) -> str:
    _real(ws)
    _confirmed(phrase)
    save_market(ws.folder, ws.market, entries, ws.now())
    with ws.write() as db:
        db.audit(ws.now(), "kullanıcı", "ayar değişikliği", {"market": ws.market, **entries})
    return "Ayarlar kaydedildi. Çalışan portföyler dondurulmuş ayarlarıyla sürer; yenileri bu ayarlarla açılır."


def current_settings(ws: Workspace) -> Dict[str, Any]:
    return dict(load_settings(ws.folder))


# Google Colab


def colab_package(ws: Workspace, data: Optional[str], permission: Optional[str]) -> Dict[str, Any]:
    """Write the notebook and the archive for upload. Real data need a written permission; Twelve Data are refused."""
    folder = ws.base.colab / "yukle"
    snapshots = ws.paths.snapshots
    if data is not None:
        resolve_inside(data, snapshots)
    try:
        digest = prepare_upload(REPOSITORY_ROOT, folder, snapshots=snapshots, data=data, permission=permission or None)
    except DataPermissionError as problem:
        raise ValueError(
            "Bu veri paketlenmedi. Gerçek veri için bulutta işleme iznini kimin verdiğini ve nerede yazdığını belirtin. "
            f"Koşulları buna izin vermeyen sağlayıcılar her zaman reddedilir. Ayrıntı: {problem}"
        ) from None
    return {"folder": str(folder), "sha256": digest, "files": sorted(path.name for path in folder.iterdir())}


def model_upload(ws: Workspace, content: bytes, sha256: str, *, keep: bool) -> Dict[str, Any]:
    """Check an uploaded model file and optionally import it. Its own name is never used."""
    if len(content) > min(MAX_UPLOAD_BYTES, MAX_FILE_BYTES):
        raise ValueError("Dosya çok büyük.")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", sha256.strip()):
        raise ValueError("SHA-256 özeti 64 karakterlik onaltılık bir değer olmalı; defterin yazdığı değeri yapıştırın.")
    if hashlib.sha256(content).hexdigest() != sha256.strip().lower():
        raise ValueError("SHA-256 özeti dosyayla eşleşmiyor; dosya açılmadı. Dosyayı ve özeti defterden yeniden alın.")
    if content.lstrip()[:1] != b"{":
        raise ValueError("Bu bir model dosyası değil. Yalnızca defterin yazdığı JSON dosyası kabul edilir.")
    temporary = _temporary(ws, content, ".json")
    try:
        if keep:
            return import_file(temporary, sha256, ws.base)
        model, description = check_file(temporary, sha256)
        return {"model_version": model.version, **description}
    except FileExistsError:
        raise ValueError("Bu model daha önce içe aktarılmış.") from None
    finally:
        temporary.unlink(missing_ok=True)


def trial(ws: Workspace, version: str) -> Trial:
    """Run an imported model on invented prices. Nothing is saved and no portfolio changes."""
    _real(ws)
    if version not in {path.stem for path in ws.base.models.glob("*.json")}:
        raise ValueError("Bu model bulunamadı.")
    return try_model(version, ws.base)


def _temporary(ws: Workspace, content: bytes, suffix: str) -> Path:
    folder = ws.base.root / "gecici"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{secrets.token_hex(8)}{suffix}"
    path.write_bytes(content)
    return path


# News and notifications


def refresh_news(ws: Workspace, show: Show) -> None:
    _real(ws)
    with ws.write() as db:
        messages = ws.extras(db).news(force=True)
    for message in messages or ["Açık haber kaynağı yok. Ayarlar: docs/paper-trading/haberler.md"]:
        show(message)


def import_news(ws: Workspace, name: str, content: bytes, source: str, permission: str) -> str:
    """Import a file of the user. The name only decides between the two formats."""
    _real(ws)
    suffix = Path(name).suffix.lower()
    if suffix not in NEWS_FILES:
        raise ValueError("Yalnızca CSV ve JSONL dosyaları kabul edilir.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("Dosya çok büyük.")
    if not source.strip() or len(permission.strip()) < 10:
        raise ValueError("Kaynağı ve kullanmanıza izin veren koşulu yazın.")
    temporary, now = _temporary(ws, content, suffix), ws.now()
    try:
        items, problems = read_file(temporary, source=source.strip(), authorisation=permission.strip(), now=now)
    finally:
        temporary.unlink(missing_ok=True)
    with ws.write() as db:
        counts = save(db, items, read_directory(ws.market, ws.folder, ws.names(db, ws.market)), ws.market, now)
        db.audit(now, "kullanıcı", "haber içe aktarma", {"source": source, "permission": permission, **counts})
    left_out = f" {len(problems)} kayıt alınmadı: {'; '.join(problems[:3])}" if problems else ""
    return f"{counts['new']} yeni haber, {counts['copies']} kopya, {counts['known']} zaten kayıtlı.{left_out}"


def send_test(ws: Workspace, phrase: str, *, sender: Callable[..., Any] = Telegram) -> str:
    """Send one test message to the permitted private chats."""
    _real(ws)
    _confirmed(phrase)
    credentials = read_credentials(ws.env_file)
    if not credentials.chats:
        raise ValueError("TELEGRAM_CHAT_IDS boş; izinli sohbet yok.")
    service = sender(credentials)
    for chat in credentials.chats:
        service.send(chat, compose("GUNLUK_OZET", ["Bu bir deneme mesajıdır."]))
    with ws.write() as db:
        db.audit(ws.now(), "kullanıcı", "telegram deneme mesajı", {"sohbet": len(credentials.chats)})
    return "Deneme mesajı gönderildi."
