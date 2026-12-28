"""Reading secrets without spreading them."""

import os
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
