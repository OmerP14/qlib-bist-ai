"""Notifications in the database: each one is written once, delivered with limits, and kept as history."""

import hashlib
import time
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Mapping, Protocol, Sequence, Tuple

from qlib_bist.paper_trading.database import Database, stamp

# Kind -> title in Turkish and hours after which an undelivered message is worthless.
KINDS: Mapping[str, Tuple[str, int]] = {
    "ACIL_DURDURMA": ("🛑 ACİL DURDURMA", 72),
    "RISK": ("⚠️ Risk uyarısı", 24),
    "HATA": ("❗ Sistem hatası", 24),
    "VERI": ("📭 Veri uyarısı", 24),
    "GUNLUK_OZET": ("📊 Günlük özet", 24),
    "HAFTALIK": ("🗓️ Haftalık özet", 48),
    "SINYAL": ("🔬 Araştırma sinyalleri", 12),
    "DUYURU": ("📰 Şirket duyurusu", 24),
}
URGENT = "ACIL_DURDURMA"
LABEL = "SANAL PORTFÖY (paper trading) – gerçek para yok, yatırım tavsiyesi değildir."
MAX_TEXT = 3500  # Telegram accepts 4096 characters
MAX_ATTEMPTS = 5
MAX_PER_RUN, MAX_PER_DAY = 10, 40  # messages; urgent ones are not counted against the day
_PAUSE = 1.1  # seconds between two messages; Telegram asks for at most one per second and chat
_LONGEST_WAIT = 6 * 3600


class Temporary(RuntimeError):
    """Nothing was delivered; a later attempt can succeed."""

    def __init__(self, message: str, after: int = 0) -> None:
        super().__init__(message)
        self.after = after


class Permanent(RuntimeError):
    """The service refused the message."""


class Unclear(RuntimeError):
    """The message may have been delivered."""


class Sender(Protocol):
    @property
    def recipients(self) -> Sequence[int]: ...

    def send(self, chat: int, text: str) -> None: ...


def compose(kind: str, lines: Sequence[str], *, synthetic: bool = False) -> str:
    """Return the text of a message, always with the paper-trading label."""
    head = [KINDS[kind][0], LABEL, *(["SENTETİK VERİ: fiyatlar uydurmadır."] if synthetic else []), ""]
    text = "\n".join([*head, *lines])
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1].rstrip() + "…"


def enqueue(db: Database, now: datetime, kind: str, key: str, text: str, *, dry_run: bool) -> bool:
    """Add a message unless one with the same key exists. Return whether it is new."""
    if LABEL not in text:
        raise ValueError("A notification needs the paper-trading label")
    if db.one("SELECT 1 FROM notifications WHERE dedupe_key = ?", [key]):
        return False
    db.add(
        "notifications",
        ignore=True,
        kind=kind,
        dedupe_key=key,
        text=text,
        created_at=stamp(now),
        expires_at=stamp(now + timedelta(hours=KINDS[kind][1])),
        status="DENEME" if dry_run else "BEKLIYOR",
    )
    return True


def recipient_name(chat: int) -> str:
    """Return a stable name for a chat, because the database does not store chat numbers."""
    return "sohbet-" + hashlib.sha256(f"qlib-bist:{chat}".encode()).hexdigest()[:10]


def _record(
    db: Database, number: int, recipient: str, status: str, detail: str, now: datetime, wait: float = 0
) -> None:
    db.run(
        """INSERT INTO deliveries VALUES (?, ?, ?, 1, ?, ?, ?) ON CONFLICT (notification_id, recipient) DO UPDATE SET
           status = excluded.status, attempts = attempts + (excluded.status = 'GONDERILIYOR'),
           next_at = excluded.next_at, detail = excluded.detail, updated_at = excluded.updated_at""",
        [number, recipient, status, stamp(now + timedelta(seconds=wait)), detail[:300], stamp(now)],
    )


def deliver(
    db: Database, sender: Sender, now: Callable[[], datetime], *, sleep: Callable[[float], None] = time.sleep
) -> int:
    """Send what is waiting, urgent messages first. Return the number of delivered messages.

    A message is marked before it is sent. If the program or the connection dies
    in between, it is not sent again, because a repeated message is worse than a
    missing one. Only emergency halts are repeated.
    """
    if not sender.recipients:
        return 0
    db.run(
        "UPDATE notifications SET status = 'SURESI_GECTI' WHERE status = 'BEKLIYOR' AND expires_at < ?", [stamp(now())]
    )
    row = db.one("SELECT count(*) AS n FROM deliveries WHERE updated_at >= ?", [stamp(now() - timedelta(days=1))])
    used, sent, calls = (row["n"] if row else 0), 0, 0
    waiting = db.rows(
        "SELECT * FROM notifications WHERE status = 'BEKLIYOR' ORDER BY kind <> ?, id LIMIT 200", [URGENT]
    )
    for message in waiting:
        urgent, open_deliveries = message["kind"] == URGENT, 0
        for chat in sender.recipients:
            name = recipient_name(chat)
            before = db.one(
                "SELECT * FROM deliveries WHERE notification_id = ? AND recipient = ?", [message["id"], name]
            )
            if before and before["status"] == "GONDERILIYOR":  # cut off during the last run
                state, detail = (
                    ("TEKRAR", "yarıda kaldı") if urgent else ("BELIRSIZ", "yarıda kaldı; tekrar gönderilmedi")
                )
                _record(db, message["id"], name, state, detail, now())
                before = {**before, "status": state, "next_at": stamp(now())}
            if before and before["status"] != "TEKRAR":
                continue
            if (
                (before and before["next_at"] > stamp(now()))
                or calls >= MAX_PER_RUN
                or (used >= MAX_PER_DAY and not urgent)
            ):
                open_deliveries += 1
                continue
            if calls:
                sleep(_PAUSE)
            calls, used = calls + 1, used + 1
            _record(db, message["id"], name, "GONDERILIYOR", "", now())
            attempt = (before["attempts"] if before else 0) + 1
            try:
                sender.send(chat, message["text"])
            except Permanent as problem:
                _record(db, message["id"], name, "BASARISIZ", str(problem), now())
            except (Temporary, Unclear) as problem:
                again = attempt < MAX_ATTEMPTS and (isinstance(problem, Temporary) or urgent)
                wait = max(getattr(problem, "after", 0), 60 * 5 ** (attempt - 1))
                state = "TEKRAR" if again else "BELIRSIZ" if isinstance(problem, Unclear) else "BASARISIZ"
                _record(db, message["id"], name, state, str(problem), now(), min(wait, _LONGEST_WAIT))
                open_deliveries += int(again)
                if isinstance(problem, Temporary):
                    calls = MAX_PER_RUN  # the service is unreachable or asks for a pause
            else:
                _record(db, message["id"], name, "GONDERILDI", "", now())
                sent += 1
        if not open_deliveries:
            row = db.one(
                "SELECT count(*) AS n FROM deliveries WHERE notification_id = ? AND status = 'GONDERILDI'",
                [message["id"]],
            )
            state = "TAMAM" if row and row["n"] else "BASARISIZ"
            db.run("UPDATE notifications SET status = ? WHERE id = ?", [state, message["id"]])
    return sent


def history(db: Database, limit: int = 30) -> List[Dict[str, Any]]:
    """Return the newest messages with their deliveries."""
    rows = db.rows("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", [limit])
    for row in rows:
        row["deliveries"] = db.rows(
            "SELECT recipient, status, attempts, detail, updated_at FROM deliveries WHERE notification_id = ?",
            [row["id"]],
        )
    return rows
