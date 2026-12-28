"""Starts the bot as a program of its own, which goes on when the dashboard is closed, and the dashboard from the menu.

The commands are fixed; nothing that a user types reaches them.
"""

import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from qlib_bist.config.paths import REPOSITORY_ROOT
from qlib_bist.paper_trading.database import ReadOnlyDatabase, stamp
from qlib_bist.paper_trading.demo import DATABASE
from qlib_bist.paper_trading.scheduler import HEARTBEAT, AlreadyRunning, is_running

COMMAND = (sys.executable, "-m", "qlib_bist.paper_trading", "baslat")
OUTPUT = "bot-cikti.log"
PANEL_MODES = ("bist", "demo", "abd")


def open_panel(mode: str) -> None:
    """Run the dashboard in this window until the user presses Ctrl+C."""
    if mode not in PANEL_MODES:
        raise ValueError(f"Bilinmeyen mod: {mode}")
    try:
        subprocess.run((sys.executable, "-m", "qlib_bist.dashboard", mode), cwd=REPOSITORY_ROOT, check=False)
    except KeyboardInterrupt:
        pass


def start_bot(root: Path, folder: Path, now: datetime, *, patience: float = 40) -> None:
    """Start the bot and wait until it reports for the first time. Its own lock prevents a second one."""
    if is_running(folder):
        raise AlreadyRunning("Bot zaten çalışıyor.")
    folder.mkdir(parents=True, exist_ok=True)
    variables = {name: value for name, value in os.environ.items() if not name.startswith("STREAMLIT_")}
    variables.update(QLIB_BIST_VAR=str(root), PYTHONUTF8="1", PYTHONPATH=str(REPOSITORY_ROOT))
    hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with (folder / OUTPUT).open("wb") as output:
        process = subprocess.Popen(
            COMMAND,
            cwd=REPOSITORY_ROOT,
            env=variables,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=hidden,
        )
    since, end = stamp(now), time.monotonic() + patience
    while time.monotonic() < end:
        if process.poll() is not None:
            text = (folder / OUTPUT).read_text(encoding="utf-8", errors="replace").strip()
            raise RuntimeError(f"Bot başlamadı: {text[-500:] or 'neden bildirilmedi'}")
        with ReadOnlyDatabase(folder / DATABASE) as db:
            if (db.control(HEARTBEAT) or "") >= since:
                return
        time.sleep(0.5)
    raise RuntimeError("Bot başlatıldı ama henüz yanıt vermedi. Biraz sonra durumunu yenileyin.")
