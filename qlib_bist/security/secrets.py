"""Reading secrets without spreading them."""

import os
import re
from pathlib import Path
from typing import Optional


def read_secret(name: str, env_file: Path) -> Optional[str]:
    """Return a value from the environment or from ``.env``, without adding it to the environment."""
    if os.environ.get(name):
        return os.environ[name]
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name:
                return value.strip().strip("\"'") or None
    return None


_SECRET_SHAPES = (
    re.compile(r"(?<!\d)\d{5,20}:[A-Za-z0-9_-]{30,100}"),  # Telegram token, also behind "bot" in an address
    re.compile(
        r"(?i)((?:api_?key|token|secret|password|authorization)[\"']?\s*[=:]\s*[\"']?(?:bearer\s+)?)[^\s\"'&,;]+"
    ),
)
HIDDEN = "***"


def redact(text: str, env_file: Path) -> str:
    """Return the text without the values of ``.env`` and without anything that looks like a secret."""
    if env_file.is_file():
        values = set()
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            value = line.partition("=")[2].strip().strip("\"'")
            if not line.lstrip().startswith("#"):
                values |= {part for part in (value, *re.split(r"[,\s]+", value)) if len(part) >= 5}
        for value in sorted(values, key=len, reverse=True):
            text = text.replace(value, HIDDEN)
    text = _SECRET_SHAPES[0].sub(HIDDEN, text)
    return _SECRET_SHAPES[1].sub(lambda found: found.group(1) + HIDDEN, text)
