"""Import of news files that the user may use: CSV or JSON Lines."""

import csv
import io
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .items import NewsError, NewsItem, make_item, parse_time

COLUMNS = ("tarih", "baslik", "metin", "adres", "kod", "tur", "kimlik")
_REQUIRED = {"tarih", "baslik"}
_MAX_BYTES, _MAX_ROWS = 20 * 1024**2, 50_000


def _rows(path: Path) -> List[Dict[str, Any]]:
    if path.stat().st_size > _MAX_BYTES:
        raise NewsError("dosya 20 MB'tan büyük")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise NewsError("dosya UTF-8 olmalı; Excel'de 'CSV UTF-8' olarak kaydedin") from None
    if path.suffix.lower() == ".jsonl":
        try:
            rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        except (json.JSONDecodeError, RecursionError):
            raise NewsError("dosyada geçersiz bir JSON satırı var") from None
        if any(not isinstance(row, dict) for row in rows):
            raise NewsError("her JSON satırı bir nesne olmalı")
    elif path.suffix.lower() == ".csv":
        first = text.split("\n", 1)[0]
        reader = csv.DictReader(io.StringIO(text), delimiter=";" if first.count(";") > first.count(",") else ",")
        try:
            rows = list(reader)
        except csv.Error as error:
            raise NewsError(f"CSV okunamadı: {error}") from None
    else:
        raise NewsError("yalnızca .csv ve .jsonl dosyaları alınır")
    if len(rows) > _MAX_ROWS:
        raise NewsError(f"dosyada {_MAX_ROWS} satırdan fazlası var")
    names = {name for row in rows for name in row}
    if rows and (not _REQUIRED <= names or not names <= set(COLUMNS)):
        raise NewsError(f"sütunlar şunlar olmalı: {', '.join(COLUMNS)} (zorunlu: tarih, baslik)")
    return rows


def read_file(
    path: Path, *, source: str, authorisation: str, now: datetime, is_synthetic: bool = False
) -> Tuple[List[NewsItem], List[str]]:
    """Return the usable items and one reason for every row that was left out."""
    items, problems = [], []
    for number, row in enumerate(_rows(Path(path)), start=1):
        cells = {name: str(row.get(name) or "") for name in COLUMNS}
        try:
            items.append(
                make_item(
                    source=source,
                    kind=cells["tur"].strip().upper() or "HABER",
                    title=cells["baslik"],
                    body=cells["metin"],
                    url=cells["adres"],
                    published_at=parse_time(cells["tarih"]),
                    external_id=cells["kimlik"],
                    codes=tuple(cells["kod"].replace(";", " ").replace(",", " ").split()),
                    authorisation=authorisation,
                    is_synthetic=is_synthetic,
                    now=now,
                )
            )
        except NewsError as problem:
            problems.append(f"{number}. kayıt alınmadı: {problem}")
    return items, problems
