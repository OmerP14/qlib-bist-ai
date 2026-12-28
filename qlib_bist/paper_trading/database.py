"""SQLite storage of the paper portfolios.

Every session of a portfolio is written in one transaction: either completely or
not at all. Unique keys make a repeated run harmless, and records of what happened
cannot be changed or deleted. Market data stay in their Parquet snapshots.
"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence

_APPLICATION_ID = 0x51424953  # marks the file as ours
_HISTORY = ("audit", "executions", "transactions", "valuations", "signals", "risk_events", "decisions")

_VERSION_1 = """
CREATE TABLE strategy_versions (
    id INTEGER PRIMARY KEY,
    market TEXT NOT NULL,
    name TEXT NOT NULL,
    version INTEGER NOT NULL,
    config TEXT NOT NULL,
    config_sha256 TEXT NOT NULL,
    model_version TEXT,
    model_sha256 TEXT,
    model_status TEXT,
    created_at TEXT NOT NULL,
    evaluation_start TEXT NOT NULL,
    retired_at TEXT,
    UNIQUE (market, name, version)
);
CREATE UNIQUE INDEX one_active_version ON strategy_versions (market, name) WHERE retired_at IS NULL;
CREATE TABLE portfolios (
    id INTEGER PRIMARY KEY,
    strategy_version_id INTEGER NOT NULL UNIQUE REFERENCES strategy_versions,
    market TEXT NOT NULL,
    currency TEXT NOT NULL,
    purpose TEXT NOT NULL CHECK (purpose IN ('RESEARCH', 'VALIDATED')),
    is_synthetic INTEGER NOT NULL,
    capital REAL NOT NULL CHECK (capital > 0),
    settled_cash REAL NOT NULL CHECK (settled_cash >= 0),
    first_session TEXT NOT NULL,
    created_at TEXT NOT NULL,
    closed_at TEXT
);
CREATE TABLE pending_cash (
    id INTEGER PRIMARY KEY,
    portfolio_id INTEGER NOT NULL REFERENCES portfolios,
    amount REAL NOT NULL CHECK (amount >= 0),
    due_session TEXT NOT NULL,
    settled_session TEXT
);
CREATE TABLE positions (
    portfolio_id INTEGER NOT NULL REFERENCES portfolios,
    instrument TEXT NOT NULL,
    shares REAL NOT NULL CHECK (shares > 0),
    average_cost REAL NOT NULL,
    PRIMARY KEY (portfolio_id, instrument)
);
CREATE TABLE targets (
    portfolio_id INTEGER NOT NULL REFERENCES portfolios,
    instrument TEXT NOT NULL,
    shares REAL NOT NULL CHECK (shares >= 0),
    priority INTEGER NOT NULL,
    last_session TEXT NOT NULL,
    PRIMARY KEY (portfolio_id, instrument)
);
CREATE TABLE decisions (
    portfolio_id INTEGER NOT NULL REFERENCES portfolios,
    session TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (portfolio_id, session)
);
CREATE TABLE signals (
    portfolio_id INTEGER NOT NULL REFERENCES portfolios,
    session TEXT NOT NULL,
    instrument TEXT NOT NULL,
    score REAL,
    rank INTEGER NOT NULL,
    weight REAL NOT NULL,
    model_version TEXT,
    note TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (portfolio_id, session, instrument)
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    portfolio_id INTEGER NOT NULL REFERENCES portfolios,
    decision_session TEXT NOT NULL,
    target_session TEXT NOT NULL,
    instrument TEXT NOT NULL,
    requested REAL NOT NULL,
    approved REAL NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('RISK_ARTIRAN', 'RISK_AZALTAN')),
    outcome TEXT NOT NULL CHECK (outcome IN ('ACCEPTED', 'REDUCED', 'REJECTED')),
    status TEXT NOT NULL CHECK (status IN ('BEKLIYOR', 'REDDEDILDI', 'GERCEKLESTI', 'KISMEN', 'GERCEKLESMEDI', 'IPTAL')),
    reference_price REAL,
    reasons TEXT NOT NULL,
    explanation TEXT NOT NULL,
    result TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL,
    UNIQUE (portfolio_id, decision_session, instrument)
);
CREATE TABLE executions (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL UNIQUE REFERENCES orders,
    session TEXT NOT NULL,
    shares REAL NOT NULL,
    price REAL NOT NULL,
    commission REAL NOT NULL,
    slippage REAL NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE TABLE transactions (
    id INTEGER PRIMARY KEY,
    portfolio_id INTEGER NOT NULL REFERENCES portfolios,
    session TEXT NOT NULL,
    kind TEXT NOT NULL,
    instrument TEXT,
    shares REAL NOT NULL DEFAULT 0,
    price REAL,
    amount REAL NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE valuations (
    portfolio_id INTEGER NOT NULL REFERENCES portfolios,
    session TEXT NOT NULL,
    value REAL NOT NULL,
    settled_cash REAL NOT NULL,
    unsettled_cash REAL NOT NULL,
    drawdown REAL NOT NULL,
    benchmark REAL,
    stale_positions INTEGER NOT NULL,
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (portfolio_id, session)
);
CREATE TABLE risk_events (
    id INTEGER PRIMARY KEY,
    portfolio_id INTEGER REFERENCES portfolios,
    session TEXT,
    code TEXT NOT NULL,
    message TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE TABLE halts (scope TEXT PRIMARY KEY, reason TEXT NOT NULL, since TEXT NOT NULL);
CREATE TABLE snapshots (
    id INTEGER PRIMARY KEY,
    market TEXT NOT NULL,
    name TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    is_synthetic INTEGER NOT NULL,
    last_session TEXT NOT NULL,
    warnings TEXT NOT NULL,
    registered_at TEXT NOT NULL,
    UNIQUE (market, name)
);
CREATE TABLE data_events (
    market TEXT NOT NULL,
    session TEXT NOT NULL,
    code TEXT NOT NULL,
    subject TEXT NOT NULL,
    message TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (market, session, code, subject)
);
CREATE TABLE job_runs (
    job TEXT NOT NULL,
    market TEXT NOT NULL,
    session TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('CALISIYOR', 'TAMAMLANDI', 'BEKLIYOR', 'HATA', 'YARIDA_KALDI')),
    attempts INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    detail TEXT NOT NULL,
    PRIMARY KEY (job, market, session)
);
CREATE TABLE control (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE audit (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL
);
""" + "".join(
    f"CREATE TRIGGER {table}_no_{verb.lower()} BEFORE {verb} ON {table} "
    f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;\n"
    for table in _HISTORY
    for verb in ("UPDATE", "DELETE")
)

_VERSION_2 = """
CREATE TABLE news (
    id INTEGER PRIMARY KEY,
    market TEXT NOT NULL,
    source TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('HABER', 'KAP')),
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    url TEXT NOT NULL,
    published_at TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at >= published_at AND available_at >= first_seen_at),
    is_synthetic INTEGER NOT NULL,
    permission TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    duplicate_of INTEGER REFERENCES news,
    UNIQUE (market, source, external_id, content_sha256)
);
CREATE INDEX news_by_time ON news (market, published_at);
CREATE TABLE news_companies (
    news_id INTEGER NOT NULL REFERENCES news,
    instrument TEXT NOT NULL,
    evidence TEXT NOT NULL CHECK (evidence IN ('KAYNAK', 'BASLIK', 'METIN')),
    relevance INTEGER NOT NULL CHECK (relevance BETWEEN 1 AND 3),
    PRIMARY KEY (news_id, instrument)
);
CREATE INDEX news_by_company ON news_companies (instrument);
CREATE TABLE news_labels (
    news_id INTEGER NOT NULL REFERENCES news,
    rules TEXT NOT NULL,
    event TEXT NOT NULL,
    events TEXT NOT NULL,
    sentiment TEXT NOT NULL CHECK (sentiment IN ('OLUMLU', 'NOTR', 'OLUMSUZ')),
    evidence TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (news_id, rules)
);
CREATE TABLE news_sources (
    source TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('TAMAM', 'HATA')),
    detail TEXT NOT NULL,
    failures INTEGER NOT NULL,
    checked_at TEXT NOT NULL,
    next_at TEXT NOT NULL
);
CREATE TABLE notifications (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    dedupe_key TEXT NOT NULL UNIQUE,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('BEKLIYOR', 'TAMAM', 'DENEME', 'BASARISIZ', 'SURESI_GECTI'))
);
CREATE TABLE deliveries (
    notification_id INTEGER NOT NULL REFERENCES notifications,
    recipient TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('GONDERILIYOR', 'GONDERILDI', 'TEKRAR', 'BELIRSIZ', 'BASARISIZ')),
    attempts INTEGER NOT NULL,
    next_at TEXT NOT NULL,
    detail TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (notification_id, recipient)
);
""" + "".join(
    f"CREATE TRIGGER {table}_no_{verb.lower()} BEFORE {verb} ON {table} "
    f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;\n"
    for table in ("news", "news_companies", "news_labels")
    for verb in ("UPDATE", "DELETE")
)

# One script per schema version. Never change a published script; append the next one.
MIGRATIONS: List[str] = [_VERSION_1, _VERSION_2]


class DatabaseError(RuntimeError):
    """The file is damaged, foreign or from a newer version."""


def stamp(moment: datetime) -> str:
    """Return a moment as UTC text that sorts by time."""
    if moment.tzinfo is None:
        raise ValueError("The moment needs a time zone")
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


class Database:
    """One file with paper portfolios."""

    def __init__(self, path: Path, *, create: bool = True) -> None:
        self.path = Path(path)
        if not create and not self.path.is_file():
            raise DatabaseError(f"{self.path} bulunamadı")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        self._connection.row_factory = sqlite3.Row
        try:
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.execute("PRAGMA synchronous = FULL")
            self._migrate()
        except BaseException as error:
            self._connection.close()
            if isinstance(error, sqlite3.DatabaseError):
                raise DatabaseError(f"{self.path} açılamadı: {error}") from error
            raise

    def _migrate(self) -> None:
        version = self._scalar("PRAGMA user_version")
        empty = not self._scalar("SELECT count(*) FROM sqlite_master")
        if not empty and self._scalar("PRAGMA application_id") != _APPLICATION_ID:
            raise DatabaseError(f"{self.path} bu programın veritabanı değil")
        if version > len(MIGRATIONS):
            raise DatabaseError(f"{self.path} daha yeni bir program sürümüyle oluşturulmuş")
        if version == len(MIGRATIONS):
            return
        if not empty:
            self.backup(self.path.with_name(f"{self.path.stem}-surum{version}-yedek.db"))
        self._upgrade(version)

    def _upgrade(self, version: int) -> None:
        for number in range(version, len(MIGRATIONS)):
            # The script and the new version number are saved together or not at all.
            script = f"BEGIN IMMEDIATE;\n{MIGRATIONS[number]}\nPRAGMA user_version = {number + 1};"
            try:
                self._connection.executescript(f"{script}\nPRAGMA application_id = {_APPLICATION_ID};\nCOMMIT;")
            except sqlite3.Error:
                if self._connection.in_transaction:
                    self._connection.execute("ROLLBACK")
                raise

    def _scalar(self, query: str) -> Any:
        return self._connection.execute(query).fetchone()[0]

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Save everything in the block together, or nothing."""
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._connection.execute("ROLLBACK")
            raise
        self._connection.execute("COMMIT")

    def rows(self, query: str, values: Sequence[Any] = ()) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._connection.execute(query, values)]

    def one(self, query: str, values: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
        row = self._connection.execute(query, values).fetchone()
        return dict(row) if row else None

    def run(self, query: str, values: Sequence[Any] = ()) -> int:
        """Execute a change and return the number of affected rows."""
        return self._connection.execute(query, values).rowcount

    def add(self, table: str, *, ignore: bool = False, **values: Any) -> int:
        """Insert a row and return its number. Table and column names come from this package only."""
        columns, marks = ", ".join(values), ", ".join("?" * len(values))
        verb = "INSERT OR IGNORE" if ignore else "INSERT"
        cursor = self._connection.execute(f"{verb} INTO {table} ({columns}) VALUES ({marks})", list(values.values()))
        return int(cursor.lastrowid or 0)

    def audit(self, now: datetime, actor: str, action: str, detail: Any = "") -> None:
        text = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False, default=str)
        self.add("audit", at=stamp(now), actor=actor, action=action, detail=text)

    def data_event(self, now: datetime, market: str, session: Any, code: str, message: str, subject: str = "") -> None:
        """Record a data problem once per session."""
        values = dict(market=market, session=str(session), code=code, subject=subject, message=message)
        self.add("data_events", ignore=True, **values, recorded_at=stamp(now))

    def control(self, name: str) -> Optional[str]:
        row = self.one("SELECT value FROM control WHERE name = ?", [name])
        return row["value"] if row else None

    def set_control(self, name: str, value: Optional[str]) -> None:
        if value is None:
            self.run("DELETE FROM control WHERE name = ?", [name])
        else:
            self.run(
                "INSERT INTO control VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value",
                [name, value],
            )

    def check(self) -> List[str]:
        """Return damage and contradictions found in the file."""
        problems = [row["integrity_check"] for row in self.rows("PRAGMA integrity_check")]
        problems = [text for text in problems if text != "ok"]
        if self.rows("PRAGMA foreign_key_check"):
            problems.append("kopuk kayıt bağlantısı")
        for row in self.rows("SELECT id, capital, settled_cash FROM portfolios"):
            moved = self.one("SELECT total(amount) AS t FROM transactions WHERE portfolio_id = ?", [row["id"]])
            due = self.one(
                "SELECT total(amount) AS t FROM pending_cash WHERE portfolio_id = ? AND settled_session IS NULL",
                [row["id"]],
            )
            assert moved is not None and due is not None
            if abs(row["capital"] + moved["t"] - row["settled_cash"] - due["t"]) > 1e-6 * row["capital"]:
                problems.append(f"portföy {row['id']}: nakit, işlemlerin toplamına uymuyor")
        held = self.rows("""SELECT p.id, x.instrument, total(x.shares) AS booked,
                      (SELECT total(shares) FROM positions q WHERE q.portfolio_id = p.id
                       AND q.instrument = x.instrument) AS held
               FROM portfolios p JOIN transactions x ON x.portfolio_id = p.id
               WHERE x.instrument IS NOT NULL GROUP BY p.id, x.instrument""")
        problems += [
            f"portföy {row['id']}: {row['instrument']} adedi işlemlere uymuyor"
            for row in held
            if abs(row["booked"] - row["held"]) > 1e-6
        ]
        return problems

    def backup(self, target: Path) -> Path:
        """Write a consistent copy, also while the bot is running."""
        target = Path(target)
        if target.exists():
            raise FileExistsError(f"{target} zaten var")
        target.parent.mkdir(parents=True, exist_ok=True)
        copy = sqlite3.connect(target)
        try:
            self._connection.backup(copy)
        finally:
            copy.close()
        return target


class ReadOnlyDatabase(Database):
    """The portfolios for display. The file is never written, created or migrated.

    A missing file looks like an empty database, and a file of an older version is
    shown from an upgraded copy in memory.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        memory = sqlite3.connect(":memory:", isolation_level=None)
        self._connection, version = memory, 0
        try:
            if self.path.is_file():
                address = f"{self.path.resolve().as_uri()}?mode=ro"
                self._connection = sqlite3.connect(address, uri=True, isolation_level=None, timeout=10)
                version = self._scalar("PRAGMA user_version")
                if self._scalar("PRAGMA application_id") != _APPLICATION_ID:
                    raise DatabaseError(f"{self.path} bu programın veritabanı değil")
                if version > len(MIGRATIONS):
                    raise DatabaseError(f"{self.path} daha yeni bir program sürümüyle oluşturulmuş")
                if version < len(MIGRATIONS):
                    source, self._connection = self._connection, memory
                    source.backup(memory)
                    source.close()
            if version < len(MIGRATIONS):
                self._upgrade(version)
            self._connection.execute("PRAGMA query_only = ON")
            self._connection.row_factory = sqlite3.Row
        except BaseException as error:
            self._connection.close()
            if isinstance(error, sqlite3.DatabaseError):
                raise DatabaseError(f"{self.path} okunamadı: {error}") from error
            raise
        finally:
            if self._connection is not memory:
                memory.close()


def restore(backup: Path, path: Path, now: datetime) -> Path:
    """Replace the database with a checked backup. The current file is kept under a new name, which is returned.

    The caller must hold the lock of the bot.
    """
    kept = Path(path).with_name(f"{Path(path).stem}-geri-yukleme-oncesi-{now:%Y%m%d-%H%M%S}.db")
    temporary = Path(path).with_suffix(".tmp")
    temporary.unlink(missing_ok=True)
    try:
        with Database(backup, create=False) as source:
            problems = source.check()
            if problems:
                raise DatabaseError(f"Yedek kullanılamaz: {'; '.join(problems)}")
            source.backup(temporary)
        if Path(path).exists():
            with Database(path) as current:
                halts = current.rows("SELECT * FROM halts")
                current.backup(kept)
        else:
            halts = []
        with Database(temporary) as restored, restored.transaction():
            for halt in halts:  # an older copy must not end an emergency halt
                restored.add("halts", ignore=True, **halt)
            restored.audit(now, "kullanıcı", "geri yükleme", str(backup))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return kept
