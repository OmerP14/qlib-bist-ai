"""Cleaning and normalising untrusted Turkish text."""

import html
import re
import unicodedata

MAX_TITLE = 300
MAX_BODY = 20_000
_TAGS = re.compile(r"<(script|style)\b.*?</\1\s*>|<!--.*?-->|<[^<>]{0,2000}>", re.IGNORECASE | re.DOTALL)
_LOWER = str.maketrans({"I": "ı", "İ": "i"})
_ASCII = str.maketrans("çğıöşü", "cgiosu")


def clean(text: str, limit: int) -> str:
    """Return plain text on one line: no markup, control, invisible or direction-changing characters."""
    text = text[: limit * 20]  # bounds the work before the final cut
    text = unicodedata.normalize("NFKC", html.unescape(_TAGS.sub(" ", text)))
    # Once more, because escaped markup only becomes visible after unescaping.
    text = _TAGS.sub(" ", text)
    text = "".join(c if unicodedata.category(c)[0] != "C" else " " if c in "\t\n\r" else "" for c in text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def lower(text: str) -> str:
    """Lower case with the Turkish rules for dotted and dotless i."""
    return text.translate(_LOWER).lower()


def fold(text: str) -> str:
    """Return a form for comparisons: Turkish lower case, without accents, so that KÂR, kâr and kar are equal."""
    text = unicodedata.normalize("NFD", lower(unicodedata.normalize("NFC", text)).translate(_ASCII))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.replace("’", "'").replace("‘", "'").replace("`", "'").split())
