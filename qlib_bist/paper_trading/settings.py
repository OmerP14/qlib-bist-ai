"""Settings of the paper portfolios, from ``var/paper/ayarlar.toml`` if it exists.

They are copied into a strategy version when it is frozen. A later change of the
file affects new versions only.
"""

import re
import shutil
import tempfile
import tomllib
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Mapping

from qlib_bist.backtesting import ASSUMPTIONS, Assumptions
from qlib_bist.config.defaults import MARKET_DEFAULTS, PRIMARY_MARKET, RISK_PROFILE
from qlib_bist.risk import PROFILES, RiskProfile

SETTINGS_FILE = "ayarlar.toml"
EXTRAS = ("haber", "telegram")  # optional sections that have nothing to do with trading
FUNDAMENTAL_FILTERS = ("yok", "pozitif_kar")
# Name in the file -> field.
_COSTS = {"baslangic_sermayesi": "capital", "komisyon": "commission", "kayma": "slippage"}
_RISK = {
    "azami_hisse": "max_position",
    "azami_sektor": "max_sector",
    "asgari_nakit": "min_cash",
    "azami_dusus": "max_drawdown",
    "azami_gunluk_kayip": "daily_loss_limit",
    "azami_emir": "max_order",
    "azami_gunluk_islem": "max_daily_turnover",
    "azami_hacim_payi": "max_participation",
}


@dataclass(frozen=True)
class MarketSettings:
    """What a new portfolio in one market is created with."""

    market: str
    costs: Assumptions  # simulation assumptions, not a broker's tariff
    risk: RiskProfile
    fundamental_filter: str = "yok"
    auto_update: bool = True  # download new prices, where a provider is permitted
    active: bool = True


def _market(code: str, entries: Mapping[str, Any]) -> MarketSettings:
    base = ASSUMPTIONS[code]
    unknown = set(entries) - set(_COSTS) - {"risk", "temel_filtre", "otomatik_guncelleme", "etkin"}
    if unknown:
        raise ValueError(f"{SETTINGS_FILE}: [{code}] bölümünde bilinmeyen ayar: {', '.join(sorted(unknown))}")
    changed = {_COSTS[name]: _number(name, value) for name, value in entries.items() if name in _COSTS}
    if changed:
        base = replace(base, **changed, source=f"{base.source}; {SETTINGS_FILE} ile değiştirildi")
    risk_entries = dict(entries.get("risk", {}))
    name = risk_entries.pop("profil", RISK_PROFILE)
    if name not in PROFILES:
        raise ValueError(f"{SETTINGS_FILE}: profil şunlardan biri olmalı: {', '.join(PROFILES)}")
    unknown = set(risk_entries) - set(_RISK)
    if unknown:
        raise ValueError(f"{SETTINGS_FILE}: [{code}.risk] bölümünde bilinmeyen ayar: {', '.join(sorted(unknown))}")
    limits = {_RISK[key]: _number(key, value) for key, value in risk_entries.items()}
    chosen = entries.get("temel_filtre", "yok")
    if chosen not in FUNDAMENTAL_FILTERS:
        raise ValueError(f"{SETTINGS_FILE}: temel_filtre şunlardan biri olmalı: {', '.join(FUNDAMENTAL_FILTERS)}")
    for key in ("otomatik_guncelleme", "etkin"):
        if type(entries.get(key, True)) is not bool:
            raise ValueError(f"{SETTINGS_FILE}: {key} true veya false olmalı")
    return MarketSettings(
        code,
        base,
        replace(PROFILES[name], **limits),
        chosen,
        entries.get("otomatik_guncelleme", True),
        entries.get("etkin", True),
    )


def _number(name: str, value: Any) -> float:
    if type(value) not in (int, float):
        raise ValueError(f"{SETTINGS_FILE}: {name} bir sayı olmalı")
    return float(value)


def read_extra(directory: Path, section: str) -> Dict[str, Any]:
    """Return one of the optional sections; empty if it does not exist."""
    path = Path(directory) / SETTINGS_FILE
    content = tomllib.loads(path.read_text(encoding="utf-8")).get(section, {}) if path.is_file() else {}
    if not isinstance(content, dict):
        raise ValueError(f"{SETTINGS_FILE}: [{section}] bir bölüm olmalı")
    return content


def load_settings(directory: Path) -> Dict[str, MarketSettings]:
    """Return the settings of every market, the primary one first."""
    path = Path(directory) / SETTINGS_FILE
    content = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    unknown = set(content) - set(MARKET_DEFAULTS) - set(EXTRAS)
    if unknown:
        raise ValueError(f"{SETTINGS_FILE}: bilinmeyen bölüm: {', '.join(sorted(unknown))}")
    order = sorted(MARKET_DEFAULTS, key=lambda code: code != PRIMARY_MARKET)
    return {code: _market(code, content.get(code, {})) for code in order}


def save_market(directory: Path, market: str, entries: Mapping[str, Any], now: datetime) -> Path:
    """Replace the section of one market and keep everything else in the file. Return the path of the file.

    ``entries`` has the names of the file, with the limits under ``risk``. The new file is checked before it
    replaces the old one, of which a copy is kept.
    """
    if market not in MARKET_DEFAULTS:
        raise ValueError(f"Bilinmeyen pazar: {market}")
    path = Path(directory) / SETTINGS_FILE
    old = path.read_text(encoding="utf-8") if path.is_file() else ""
    kept, skip = [], False
    for line in old.splitlines():
        if re.match(r"\s*\[", line):
            skip = re.match(rf"\s*\[+\s*[\"']?{market}[\"']?\s*[.\]]", line) is not None
        if not skip:
            kept.append(line)

    def value(item: Any) -> str:
        if isinstance(item, bool):
            return str(item).lower()
        if isinstance(item, (int, float)):
            return repr(item)
        if not re.fullmatch(r"[a-z_]{1,40}", str(item)):
            raise ValueError("Geçersiz ayar değeri")
        return f'"{item}"'

    plain = [f"{name} = {value(item)}" for name, item in entries.items() if name != "risk"]
    limits = [f"{name} = {value(item)}" for name, item in entries.get("risk", {}).items()]
    text = "\n".join([*kept, "", f"[{market}]", *plain, "", f"[{market}.risk]", *limits, ""]).lstrip("\n")
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / SETTINGS_FILE).write_text(text, encoding="utf-8")
        load_settings(Path(folder))  # raises for anything that the bot would not accept
    before, after = (tomllib.loads(content) for content in (old, text))
    if {k: v for k, v in before.items() if k != market} != {k: v for k, v in after.items() if k != market}:
        raise ValueError(f"{SETTINGS_FILE} otomatik değiştirilemedi; dosyayı elle düzenleyin")
    path.parent.mkdir(parents=True, exist_ok=True)
    if old:
        shutil.copyfile(path, path.with_name(f"ayarlar-{now:%Y%m%d-%H%M%S-%f}.toml"))
    temporary = path.with_suffix(".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)
    return path
