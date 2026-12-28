"""Turns what the bot recorded into messages. It only reads the records of the portfolios."""

from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterator, List, Sequence, Tuple

from qlib_bist.news.classify import EVENTS, SENTIMENTS
from qlib_bist.news.items import local_time
from qlib_bist.news.store import known_news
from qlib_bist.paper_trading.database import Database, stamp
from qlib_bist.paper_trading.engine import ALL
from qlib_bist.paper_trading.monitoring import NOT_STARTED
from qlib_bist.paper_trading.reports import number, percent
from qlib_bist.paper_trading.scheduler import JOB_TITLES
from qlib_bist.paper_trading.strategies import BY_NAME

from .outbox import compose, enqueue
from .telegram import TelegramSettings

START = "bildirim_baslangici"
Message = Tuple[str, str, str]  # kind, key, text
_PORTFOLIOS = """SELECT p.*, v.name, v.version, v.model_version, v.model_status FROM portfolios p
    JOIN strategy_versions v ON v.id = p.strategy_version_id WHERE p.closed_at IS NULL"""


def _titles(db: Database) -> Dict[int, Dict[str, Any]]:
    return {
        row["id"]: {**row, "title": f"{row['market']} {BY_NAME[row['name']].title}"} for row in db.rows(_PORTFOLIOS)
    }


def _halts(db: Database, since: str) -> Iterator[Message]:
    for row in db.rows("SELECT * FROM halts WHERE since >= ?", [since]):
        scope = "Tüm portföyler" if row["scope"] == ALL else f"Portföy {row['scope']}"
        lines = [
            f"{scope} durduruldu.",
            f"Neden: {row['reason']}",
            "Pozisyonlar satılmadı. Kaldırmak yalnızca bilgisayardan mümkündür.",
        ]
        yield "ACIL_DURDURMA", f"durdurma:{row['scope']}:{row['since']}", compose("ACIL_DURDURMA", lines)


def _risks(db: Database, since: str) -> Iterator[Message]:
    names, groups = _titles(db), {}  # type: Dict[int, Dict[str, Any]], Dict[Tuple, List[str]]
    # A halt has its own message.
    for row in db.rows("SELECT * FROM risk_events WHERE recorded_at >= ? AND code <> 'halted' ORDER BY id", [since]):
        groups.setdefault((row["portfolio_id"], row["session"] or row["recorded_at"][:10]), []).append(row["message"])
    for (portfolio, session), texts in groups.items():
        entry = names.get(portfolio)
        lines = [f"{session} · {entry['title'] if entry else 'Tüm portföyler'}", *(f"• {text}" for text in texts[:10])]
        text = compose("RISK", lines, synthetic=bool(entry and entry["is_synthetic"]))
        yield "RISK", f"risk:{portfolio}:{session}", text


def _jobs(db: Database, since: str) -> Iterator[Message]:
    for row in db.rows("SELECT * FROM job_runs WHERE finished_at >= ? ORDER BY finished_at", [since]):
        market, session, title = row["market"], row["session"], JOB_TITLES.get(row["job"], row["job"])
        if row["status"] == "HATA":
            lines = [f"{market} {session}: {title} tamamlanamadı.", row["detail"][:300], "Ayrıntı: .\\bot.cmd durum"]
            yield "HATA", f"hata:{row['job']}:{market}:{session}", compose("HATA", lines)
        elif row["status"] == "BEKLIYOR" and row["detail"].startswith("DATA_UNAVAILABLE"):
            week = date.fromisoformat(session).isocalendar()
            lines = [
                f"{market}: DATA_UNAVAILABLE. İzinli fiyat verisi yok; işlem yapılmıyor. Bu hatırlatma haftada bir gelir."
            ]
            yield "VERI", f"veri-yok:{market}:{week[0]}-{week[1]}", compose("VERI", lines)
        elif row["status"] == "BEKLIYOR" and row["detail"].startswith(NOT_STARTED[:20]):
            continue  # waiting for a decision of the user, not a problem
        elif row["status"] == "BEKLIYOR":
            yield "VERI", f"veri-bekleniyor:{market}:{session}", compose(
                "VERI", [f"{market} {session}: {row['detail'][:300]}"]
            )
        elif row["status"] == "TAMAMLANDI" and row["job"] in (
            "rapor",
            "haftalik",
        ):  # the monthly report stays on this computer
            yield from _summary(db, market, session, weekly=row["job"] == "haftalik")
    for row in db.rows("SELECT * FROM news_sources WHERE failures >= 3 AND checked_at >= ?", [since]):
        lines = [f"Haber kaynağı {row['source']} {row['failures']} kez yanıt vermedi. Portföyler etkilenmez."]
        yield "HATA", f"haber:{row['source']}:{row['checked_at'][:10]}", compose("HATA", lines)


def _summary(db: Database, market: str, session: str, *, weekly: bool) -> Iterator[Message]:
    lines, synthetic = [], False
    for row in _titles(db).values():
        values = db.rows(
            "SELECT * FROM valuations WHERE portfolio_id = ? AND session <= ? ORDER BY session DESC LIMIT 6",
            [row["id"], session],
        )
        if row["market"] != market or not values or values[0]["session"] != session:
            continue
        synthetic = synthetic or bool(row["is_synthetic"])
        steps = min(5 if weekly else 1, len(values) - 1)
        change = percent(values[0]["value"] / values[steps]["value"] - 1) if steps else "ilk gün"
        total = percent(values[0]["value"] / row["capital"] - 1)
        lines.append(
            f"• {row['title']}: {number(values[0]['value'], 0)} {row['currency']} "
            f"({'son 5 seans' if weekly else 'gün'} {change}, toplam {total}, düşüş {percent(values[0]['drawdown'])})"
        )
    if lines:
        kind = "HAFTALIK" if weekly else "GUNLUK_OZET"
        text = compose(kind, [f"{market} · {session}", *lines], synthetic=synthetic)
        yield kind, f"{'hafta' if weekly else 'gun'}:{market}:{session}", text


def _signals(db: Database, since: str) -> Iterator[Message]:
    for row in _titles(db).values():
        if not row["model_version"]:
            continue
        for decision in db.rows(
            "SELECT session FROM decisions WHERE portfolio_id = ? AND recorded_at >= ? ORDER BY session",
            [row["id"], since],
        ):
            chosen = db.rows(
                "SELECT instrument, rank FROM signals WHERE portfolio_id = ? AND session = ? AND weight > 0 ORDER BY rank LIMIT 10",
                [row["id"], decision["session"]],
            )
            if chosen:
                lines = [
                    f"{row['title']} · {decision['session']}",
                    f"Modelin üst sıraları: {', '.join(entry['instrument'] for entry in chosen)}",
                    f"Model durumu: {row['model_status']}. Tahmin gücü kanıtlanmadı.",
                ]
                text = compose("SINYAL", lines, synthetic=bool(row["is_synthetic"]))
                yield "SINYAL", f"sinyal:{row['id']}:{decision['session']}", text


def _news(db: Database, since: str, now: datetime, watched: Sequence[str], market: str) -> Iterator[Message]:
    held = {row["instrument"] for row in db.rows("SELECT DISTINCT instrument FROM positions")}
    followed = held | set(watched)
    for row in known_news(db, market, now, days=2, limit=200):
        if row["available_at"] < since or row["event"] == "DIGER":
            continue
        subjects = {
            entry["instrument"]
            for entry in db.rows(
                "SELECT instrument FROM news_companies WHERE news_id = ? AND relevance = 3", [row["id"]]
            )
        }
        general = not row["instruments"] and row["event"] == "DUZENLEYICI_KARAR"
        if not general and not subjects & followed:
            continue
        lines = [
            f"{', '.join(sorted(subjects & followed)) or 'Piyasa geneli'}: {row['title']}",
            f"Kaynak: {row['source']} · {local_time(row['published_at'])}",
            f"Otomatik sınıf: {EVENTS[row['event']]}, {SENTIMENTS[row['sentiment']]} (kural tabanlı, yanılabilir)",
            *([row["url"]] if row["url"] else []),
        ]
        yield "DUYURU", f"haber:{row['id']}", compose("DUYURU", lines, synthetic=bool(row["is_synthetic"]))


def pending(
    db: Database, now: datetime, since: datetime, settings: TelegramSettings, *, market: str = "BIST"
) -> List[Message]:
    """Return the messages for everything recorded since ``since``, without changing anything."""
    start = stamp(since)
    found = [
        *_halts(db, start),
        *_risks(db, start),
        *_jobs(db, start),
        *_signals(db, start),
        *_news(db, start, now, settings.watched, market),
    ]
    return [message for message in found if message[0] in settings.kinds]


def collect(db: Database, now: datetime, settings: TelegramSettings) -> int:
    """Write new messages to the outbox. What happened before notifications were switched on is not reported."""
    if settings.mode == "KAPALI":
        if db.control(START) is not None:
            db.set_control(START, None)
        return 0
    begun = db.control(START)
    if begun is None:
        db.set_control(START, stamp(now))
        return 0
    # A short window keeps this cheap; the keys prevent repetition.
    since = max(datetime.fromisoformat(begun), now - timedelta(days=3))
    dry_run = settings.mode == "DENEME"
    return sum(
        enqueue(db, now, kind, key, text, dry_run=dry_run) for kind, key, text in pending(db, now, since, settings)
    )
