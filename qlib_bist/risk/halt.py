"""Emergency halt for paper trading. It stays active until a person releases it."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


class HaltSwitch:
    """The halt is active as long as its file exists, whatever the file contains, and survives a restart."""

    def __init__(self, directory: Path) -> None:
        self.path = Path(directory) / "HALTED.json"
        self._log = Path(directory) / "halt-log.jsonl"

    def _record(self, event: str, reason: str) -> str:
        entry = json.dumps(
            {"event": event, "reason": reason, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
            ensure_ascii=False,
        )
        with self._log.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(entry + "\n")
        return entry

    def trip(self, reason: str) -> None:
        """Stop all paper orders. An active halt keeps its first reason."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self.path.open("x", encoding="utf-8") as stream:
                json.dump({"reason": reason}, stream, ensure_ascii=False)
        except FileExistsError:
            return
        self._record("halted", reason)

    @property
    def reason(self) -> Optional[str]:
        """Why trading is halted, or ``None`` if it is not."""
        if not self.path.exists():
            return None
        try:
            return str(json.loads(self.path.read_text(encoding="utf-8"))["reason"])
        except (OSError, ValueError, KeyError, TypeError):
            return "bilinmeyen neden (durdurma dosyası okunamadı)"

    def release(self, reason: str) -> None:
        """Allow orders again. Only call this on the instruction of a person."""
        if not reason.strip():
            raise ValueError("A reason is required")
        if self.path.exists():
            self._record("released", reason)
            self.path.unlink()
