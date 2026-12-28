"""Starts the dashboard on this computer only: ``panel.cmd bist`` or ``panel.cmd demo``; ``menu`` offers a choice."""

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from filelock import FileLock, Timeout

from qlib_bist.config.paths import RuntimePaths
from qlib_bist.security import require_loopback

from .actions import MAX_UPLOAD_BYTES
from .jobs import explain
from .theme import MODE_VARIABLE, NAME, OPTIONS

HOST = "127.0.0.1"
DEFAULT_PORT = 8501


def options(port: int, *, browser: bool = True) -> Dict[str, Any]:
    """Return the settings of Streamlit. They take precedence over any configuration file."""
    require_loopback(HOST)
    return {
        "server.address": HOST,
        "server.port": port,
        "server.headless": not browser,
        "server.allowedHosts": [HOST, "localhost"],  # against other websites that point their name at this computer
        "server.enableCORS": True,
        "server.enableXsrfProtection": True,
        "server.enableStaticServing": False,
        "server.enableAgentApi": False,
        "server.fileWatcherType": "none",
        "server.maxUploadSize": MAX_UPLOAD_BYTES // 1024**2,
        "server.showEmailPrompt": False,
        "browser.serverAddress": HOST,
        "browser.gatherUsageStats": False,
        "client.showErrorDetails": "none",
        "client.toolbarMode": "minimal",
        "runner.magicEnabled": False,
        "global.developmentMode": False,
        **OPTIONS,
    }


def command(port: int, *, browser: bool = True) -> List[str]:
    values = []
    for name, value in options(port, browser=browser).items():
        for item in value if isinstance(value, list) else [value]:
            values.append(f"--{name}={str(item).lower() if isinstance(item, bool) else item}")
    return ["run", str(Path(__file__).with_name("app.py")), *values]


def main(arguments: Optional[List[str]] = None) -> int:
    if (sys.argv[1:] if arguments is None else arguments) == ["menu"]:
        from .menu import run_menu

        return run_menu()
    parser = argparse.ArgumentParser(prog="panel", description=f"{NAME}: yalnızca bu bilgisayarda çalışan panel.")
    parser.add_argument("mod", nargs="?", choices=["bist", "demo", "abd"], default="bist", help="açılış modu")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--tarayici-acma", action="store_true", help="tarayıcıyı kendiliğinden açma")
    chosen = parser.parse_args(arguments)
    if not 1024 <= chosen.port <= 65535:
        parser.error("port 1024 ile 65535 arasında olmalı")
    paths = RuntimePaths()
    paths.root.mkdir(parents=True, exist_ok=True)
    lock = FileLock(paths.root / "panel.lock", timeout=0)
    try:
        lock.acquire()
    except Timeout:
        print("Panel zaten açık. Adresi, panelin açıldığı pencerede yazar; kapatmak için orada Ctrl+C.")
        return 1
    try:
        if chosen.mod == "demo":
            _prepare_demo(paths)
        os.environ[MODE_VARIABLE] = {"abd": "us"}.get(chosen.mod, chosen.mod)
        print(
            f"{NAME} açılıyor: http://{HOST}:{chosen.port}\nKapatmak için bu pencerede Ctrl+C. Bot bundan etkilenmez."
        )
        from streamlit.web import cli

        cli.main(
            args=command(chosen.port, browser=not chosen.tarayici_acma), prog_name="streamlit", standalone_mode=False
        )
    except (OSError, ValueError, RuntimeError) as problem:
        print(f"HATA: {explain(problem)}", file=sys.stderr)
        return 1
    finally:
        lock.release()
    return 0


def _prepare_demo(paths: RuntimePaths) -> None:
    from .actions import make_demo
    from .workspace import MODES, Workspace

    ws = Workspace(MODES["demo"], paths)
    if ws.file.is_file():
        return
    print("Sentetik demo hazırlanıyor; yaklaşık yarım dakika sürer.")
    make_demo(ws, print)


if __name__ == "__main__":
    sys.exit(main())
