"""Storage of news in the database of the bot, and reading it as it was known at a moment."""

import json
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Set

from qlib_bist.paper_trading.clock import MarketClock
from qlib_bist.paper_trading.database import Database, stamp

from .classify import OTHER, RULES, Analysis, analyse
from .companies import Directory
from .items import NewsItem
from .text import fold

_SAME_STORY = timedelta(days=3)
_SIMILAR = 0.8  # share of common words of two titles
_COLUMNS = """n.id, n.source, n.kind, n.title, n.body, n.url, n.published_at, n.available_at, n.is_synthetic,
    l.event, l.events, l.sentiment, l.evidence AS label_evidence"""
# What was known at a moment: published and collected by then, no copies, only the newest wording of a text.
_KNOWN = """n.market = ? AND n.available_at <= ? AND n.duplicate_of IS NULL AND NOT EXISTS (
    SELECT 1 FROM news r WHERE r.source = n.source AND r.external_id = n.external_id AND r.id > n.id
    AND r.available_at <= ?)"""


def _words(title: str) -> Set[str]:
    return set(re.findall(r"\w+", fold(title)))


def _original(db: Database, item: NewsItem, market: str, available: str) -> Optional[int]:
    """Return an earlier item that tells the same story. Different numbers mean different stories."""
    first, last = (stamp(item.published_at + side * _SAME_STORY) for side in (-1, 1))
    words = _words(item.title)
    for row in db.rows(
        """SELECT id, source, kind, external_id, title FROM news WHERE market = ? AND duplicate_of IS NULL
           AND published_at BETWEEN ? AND ? AND available_at <= ? ORDER BY id""",
        [market, first, last, available],
    ):
        if row["source"] == item.source and (item.kind == "KAP" or row["external_id"] == item.external_id):
            continue  # a company may repeat the same subject every day; a changed text is a new wording, not a copy
        other = _words(row["title"])
        numbers = [{word for word in side if any(c.isdigit() for c in word)} for side in (words, other)]
        if numbers[0] == numbers[1] and len(words & other) >= _SIMILAR * len(words | other):
            return int(row["id"])
    return None


def save(db: Database, items: Sequence[NewsItem], directory: Directory, market: str, now: datetime) -> Dict[str, int]:
    """Save new items with their companies and labels, all or nothing. Known items are skipped."""
    counts = {"new": 0, "known": 0, "copies": 0}
    with db.transaction():
        for item in sorted(items, key=lambda i: i.published_at):
            if db.one(
                "SELECT 1 FROM news WHERE market = ? AND source = ? AND external_id = ? AND content_sha256 = ?",
                [market, item.source, item.external_id, item.digest],
            ):
                counts["known"] += 1
                continue
            available = max(stamp(item.published_at), stamp(now))
            original = _original(db, item, market, available)
            number = db.add(
                "news",
                market=market,
                source=item.source,
                kind=item.kind,
                external_id=item.external_id,
                title=item.title,
                body=item.body,
                url=item.url,
                published_at=stamp(item.published_at),
                first_seen_at=stamp(now),
                available_at=available,
                is_synthetic=int(item.is_synthetic),
                permission=item.authorisation[:500],
                content_sha256=item.digest,
                duplicate_of=original,
            )
            label = analyse(item.title, item.body)
            for match in directory.match(item, has_event=label.event != OTHER):
                db.add(
                    "news_companies",
                    news_id=number,
                    instrument=match.code,
                    evidence=match.evidence,
                    relevance=match.relevance,
                )
            _label(db, number, label, now)
            counts["copies" if original else "new"] += 1
    return counts


def _label(db: Database, number: int, label: Analysis, now: datetime) -> None:
    db.add(
        "news_labels",
        news_id=number,
        rules=RULES,
        event=label.event,
        events=json.dumps(label.events),
        sentiment=label.sentiment,
        evidence=json.dumps(label.evidence, ensure_ascii=False),
        recorded_at=stamp(now),
    )


def label_missing(db: Database, now: datetime) -> int:
    """Apply the current rules to items that only have labels of older rules."""
    with db.transaction():
        rows = db.rows(
            "SELECT id, title, body FROM news WHERE id NOT IN (SELECT news_id FROM news_labels WHERE rules = ?)",
            [RULES],
        )
        for row in rows:
            _label(db, row["id"], analyse(row["title"], row["body"]), now)
    return len(rows)


def known_news(
    db: Database, market: str, moment: datetime, *, instrument: Optional[str] = None, days: int = 30, limit: int = 50
) -> List[Dict[str, Any]]:
    """Return news that this computer had at ``moment``, newest first. Later items are never included."""
    until, since = stamp(moment), stamp(moment - timedelta(days=days))
    columns, tables, values = _COLUMNS, "news n JOIN news_labels l ON l.news_id = n.id AND l.rules = ?", [RULES]
    condition, order = _KNOWN + " AND n.published_at >= ?", "n.published_at DESC, n.id DESC"
    if instrument is not None:
        columns += ", c.evidence AS match, c.relevance"
        tables += " JOIN news_companies c ON c.news_id = n.id AND c.instrument = ?"
        values.append(instrument)
    values += [market, until, until, since]
    rows = db.rows(f"SELECT {columns} FROM {tables} WHERE {condition} ORDER BY {order} LIMIT {int(limit)}", values)
    for row in rows:
        row["events"], row["label_evidence"] = json.loads(row["events"]), json.loads(row["label_evidence"])
        row["instruments"] = [
            entry["instrument"]
            for entry in db.rows(
                "SELECT instrument FROM news_companies WHERE news_id = ? ORDER BY instrument", [row["id"]]
            )
        ]
    return rows


def first_decision(clock: MarketClock, available: datetime) -> Optional[Any]:
    """Return the first session whose evening decision may use something that became available at ``available``.

    An order from that decision is filled at the open of the following session.
    """
    for session in clock.sessions:
        if clock.ready_at(session.day) >= available:
            return session.day
    return None


def sentiment_table(db: Database, market: str, moment: datetime, *, days: int = 30) -> List[Dict[str, Any]]:
    """Count the sentiments of every company. Counts are shown instead of an invented score."""
    table: Dict[str, Dict[str, Any]] = {}
    for row in known_news(db, market, moment, days=days, limit=5000):
        for code in row["instruments"]:
            entry = table.setdefault(code, {"instrument": code, "OLUMLU": 0, "NOTR": 0, "OLUMSUZ": 0, "events": {}})
            entry[row["sentiment"]] += 1
            entry["events"][row["event"]] = entry["events"].get(row["event"], 0) + 1
    return sorted(table.values(), key=lambda e: (-(e["OLUMLU"] + e["NOTR"] + e["OLUMSUZ"]), e["instrument"]))
