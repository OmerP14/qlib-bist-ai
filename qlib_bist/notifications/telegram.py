"""Sending text through the Telegram Bot API. The only file here that uses the network.

The token is part of the address, so no exception, log line or stored text may
contain an address. Messages are never read: there are no commands.
"""

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import requests

from qlib_bist.config.paths import REPOSITORY_ROOT
from qlib_bist.security.secrets import read_secret

from .outbox import KINDS, Permanent, Temporary, Unclear

TOKEN_VARIABLE = "TELEGRAM_BOT_TOKEN"
CHATS_VARIABLE = "TELEGRAM_CHAT_IDS"
_ROOT = "https://api.telegram.org"
_TIMEOUT = (5, 10)
_MAX_ANSWER = 1024**2


@dataclass(frozen=True)
class TelegramSettings:
    """The section ``[telegram]`` of ``ayarlar.toml``. Off by default; when on, a dry run by default."""

    active: bool = False
    dry_run: bool = True
    kinds: Tuple[str, ...] = tuple(KINDS)
    watched: Tuple[str, ...] = ()  # shares whose news are reported in addition to those held

    @property
    def mode(self) -> str:
        return "KAPALI" if not self.active else "DENEME" if self.dry_run else "ACIK"


def telegram_settings(entries: Mapping[str, Any]) -> TelegramSettings:
    unknown = set(entries) - {"etkin", "deneme", "turler", "takip"}
    if unknown:
        # Values are not repeated: somebody may have put the token here.
        raise ValueError(
            f"[telegram] bölümünde bilinmeyen ayar: {', '.join(sorted(unknown))}. Anahtar .env dosyasına yazılır."
        )
    active, dry_run = entries.get("etkin", False), entries.get("deneme", True)
    kinds, watched = entries.get("turler", list(KINDS)), entries.get("takip", [])
    if type(active) is not bool or type(dry_run) is not bool:
        raise ValueError("[telegram]: etkin ve deneme true veya false olmalı")
    if not isinstance(kinds, list) or not set(kinds) <= set(KINDS):
        raise ValueError(f"[telegram]: turler şunlardan oluşmalı: {', '.join(KINDS)}")
    if not isinstance(watched, list) or any(not re.fullmatch(r"[A-Z0-9]{1,10}", str(code)) for code in watched):
        raise ValueError("[telegram]: takip hisse kodlarından oluşan bir liste olmalı")
    return TelegramSettings(active, dry_run, tuple(kinds), tuple(watched))


@dataclass(frozen=True)
class Credentials:
    """Token and permitted chats. The token does not appear in ``repr``."""

    token: str = field(repr=False)
    chats: Tuple[int, ...] = field(repr=False)


def read_credentials(env_file: Path = REPOSITORY_ROOT / ".env") -> Credentials:
    """Read and check the credentials. Errors never repeat what was read."""
    token = read_secret(TOKEN_VARIABLE, env_file) or ""
    if not re.fullmatch(r"\d{5,20}:[A-Za-z0-9_-]{30,100}", token):
        raise ValueError(f"{TOKEN_VARIABLE} .env dosyasında yok veya biçimi hatalı")
    return Credentials(token, read_chats(env_file))


def read_chats(env_file: Path = REPOSITORY_ROOT / ".env") -> Tuple[int, ...]:
    parts = (read_secret(CHATS_VARIABLE, env_file) or "").replace(",", " ").split()
    if any(not re.fullmatch(r"[1-9]\d{0,18}", part) for part in parts):
        raise ValueError(
            f"{CHATS_VARIABLE} yalnızca kişisel sohbet numaralarından oluşmalı; grup ve kanal kabul edilmez"
        )
    return tuple(dict.fromkeys(int(part) for part in parts))


class Telegram:
    """Sends to permitted private chats only."""

    def __init__(self, credentials: Credentials, *, session: Optional[Any] = None) -> None:
        self._credentials, self._session = credentials, session or requests.Session()
        self.recipients = credentials.chats
        # At DEBUG level this logger writes the path of every request, which contains the token.
        logger = logging.getLogger("urllib3.connectionpool")
        if logger.getEffectiveLevel() < logging.INFO:
            logger.setLevel(logging.INFO)

    def _call(self, method: str, values: Dict[str, Any]) -> Any:
        problem: Exception
        try:
            with self._session.post(
                f"{_ROOT}/bot{self._credentials.token}/{method}",
                json=values,
                timeout=_TIMEOUT,
                allow_redirects=False,
                stream=True,
            ) as answer:
                status = answer.status_code
                body = answer.raw.read(_MAX_ANSWER, decode_content=True)
            content = requests.compat.json.loads(body)
            if not isinstance(content, dict):
                raise ValueError
        except requests.ConnectTimeout:
            problem = Temporary("Telegram'a bağlanılamadı")
        except requests.Timeout:
            problem = Unclear("Telegram zamanında yanıt vermedi; mesaj gitmiş olabilir")
        except requests.ConnectionError as error:
            # Refused before anything was sent, or cut off in the middle.
            sent = "aborted" in str(error).lower() or "reset" in str(error).lower()
            problem = Unclear("Bağlantı koptu; mesaj gitmiş olabilir") if sent else Temporary("Telegram'a ulaşılamadı")
        except Exception as error:
            problem = Unclear(f"Telegram yanıtı okunamadı ({type(error).__name__})")
        else:
            if status == 200 and content.get("ok") is True:
                return content.get("result")
            if status == 429:
                pause = (content.get("parameters") or {}).get("retry_after")
                problem = Temporary("Telegram hız sınırı", pause if type(pause) is int and pause > 0 else 60)
            elif status >= 500:
                problem = Temporary(f"Telegram sunucu hatası ({status})")
            else:
                reasons = {
                    401: "anahtar geçersiz",
                    403: "bot engellenmiş veya sohbet başlatılmamış",
                    400: "istek reddedildi",
                }
                problem = Permanent(f"Telegram: {reasons.get(status, 'beklenmeyen yanıt')} ({status})")
        raise problem from None  # the original exception contains the address

    def send(self, chat: int, text: str) -> None:
        if chat not in self._credentials.chats:
            raise Permanent("Sohbet izin listesinde yok")
        # No parse_mode: text from news must not become formatting or hidden links.
        values = {"chat_id": chat, "text": text, "link_preview_options": {"is_disabled": True}}
        self._call("sendMessage", values)

    def name(self) -> str:
        """Return the name of the bot, which proves that the token works."""
        return str((self._call("getMe", {}) or {}).get("username", ""))[:64]

    def waiting_chats(self) -> List[int]:
        """Return the numbers of private chats that wrote to the bot in the last day. The texts are not used."""
        found = []
        for update in self._call("getUpdates", {"limit": 100, "timeout": 0, "allowed_updates": ["message"]}) or []:
            chat = ((update or {}).get("message") or {}).get("chat") or {}
            if chat.get("type") == "private" and type(chat.get("id")) is int:
                found.append(chat["id"])
        return list(dict.fromkeys(found))
