"""Ayarlar ve Sistem."""

import sys
from importlib import metadata
from typing import Any, Dict, List

import pandas as pd
import streamlit as st

from qlib_bist.data.calendars import BIST_YEARS, US_YEARS
from qlib_bist.data.importer import csv_columns
from qlib_bist.news.items import local_time
from qlib_bist.paper_trading.database import DatabaseError
from qlib_bist.paper_trading.readiness import (
    LEVEL_NOTES,
    LEVEL_TITLES,
    RESEARCH_SESSIONS,
    RESEARCH_SHARES,
    SESSIONS_NEEDED,
    Readiness,
    check_data,
)
from qlib_bist.paper_trading.reports import COST_NOTE, number
from qlib_bist.paper_trading.scheduler import HEARTBEAT, JOB_TITLES
from qlib_bist.paper_trading.settings import FUNDAMENTAL_FILTERS
from qlib_bist.paper_trading.strategies import MIN_TRAINING_SHARES, STRATEGIES
from qlib_bist.paper_trading.updates import source_of
from qlib_bist.risk import PROFILES
from qlib_bist.security.secrets import read_secret, redact

from .. import actions, queries, ui
from ..frame import Frame, controls, running
from ..jobs import JOBS
from ..process import OUTPUT
from .risk import _PROFILES

_PACKAGES = ("streamlit", "plotly", "pandas", "numpy", "scikit-learn", "duckdb", "pyarrow", "pyqlib")
_LIMITS = {
    "azami_hisse": ("max_position", "Bir hissenin azami payı (%)"),
    "azami_sektor": ("max_sector", "Bir sektörün azami payı (%)"),
    "asgari_nakit": ("min_cash", "Asgari nakit (%)"),
    "azami_dusus": ("max_drawdown", "Durduran düşüş (%)"),
    "azami_gunluk_kayip": ("daily_loss_limit", "Azami günlük kayıp (%)"),
    "azami_emir": ("max_order", "Azami emir (%)"),
    "azami_gunluk_islem": ("max_daily_turnover", "Azami günlük işlem (%)"),
}
_LOG_BYTES = 60_000


def show(f: Frame) -> None:
    st.header("Kontroller")
    controls(f, "system")
    health, data, settings, logs = st.tabs(["Durum", "Veri", "Simülasyon ayarları", "Günlük"])
    with health:
        _health(f)
    with data:
        _data(f)
    with settings:
        _settings(f)
    with logs:
        _logs(f)


def _health(f: Frame) -> None:
    ws = f.ws
    try:
        problems = f.remember("check", f.db.check)
    except DatabaseError as problem:
        problems = [str(problem)]
    exists = ws.file.is_file()
    size = f"{ws.file.stat().st_size / 1024**2:.1f} MB".replace(".", ",") if exists else "henüz oluşmadı"
    beat = f.db.control(HEARTBEAT)
    state = "Demo" if ws.demo else "Çalışıyor" if running(ws) else "Kapalı"
    ui.strip(
        [
            ("Veritabanı", "Sağlam" if not problems else "Sorunlu", size, "small" if not problems else "down small"),
            ("Zamanlayıcı", state, f"son yanıt {local_time(beat)}" if beat else "henüz çalışmadı", "small"),
            ("Python", ".".join(map(str, sys.version_info[:3])), "yalıtılmış ortam", "small"),
            (
                "Takvim",
                f"{(BIST_YEARS if ws.market == 'BIST' else US_YEARS)[-1]} sonuna kadar",
                "resmî tatiller",
                "small",
            ),
        ]
    )
    if problems:
        ui.items([(text, "") for text in problems], "")
    st.header("Son işler")
    jobs = queries.jobs(f.db, ws.market)
    if len(jobs):
        jobs["job"] = jobs["job"].map(JOB_TITLES)
    ui.table(
        jobs,
        {
            "session": ("Seans", ui.DAY),
            "job": ("İş", None),
            "status": ("Durum", None),
            "attempts": ("Deneme", ui.WHOLE),
            "detail": ("Ayrıntı", None),
        },
        key="jobs",
        nothing="Henüz çalışmış bir iş yok.",
    )
    st.header("Paketler")
    versions = [{"name": name, "version": _version(name)} for name in _PACKAGES]
    ui.table(pd.DataFrame(versions), {"name": ("Paket", None), "version": ("Sürüm", None)}, key="packages")
    if not ws.demo and exists and st.button("Veritabanını yedekle", icon=":material/save:", disabled=JOBS.busy):
        try:
            ui.flash(actions.back_up(ws))
        except Exception as problem:
            ui.flash(ui.explain(problem), "error")
        st.rerun()


def _version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "kurulu değil"


def _data(f: Frame) -> None:
    ws = f.ws
    key = "tanımlı" if read_secret("TWELVE_DATA_API_KEY", ws.env_file) else "tanımlı değil"
    rows = [
        ("Borsa İstanbul fiyatları", "DATA_UNAVAILABLE", "Yazılı izin veya DataStore satın alımı gerekir"),
        ("KAP (MKK API Portal)", "DATA_UNAVAILABLE", "Bireysel kullanım koşulları doğrulanmadı"),
        ("Twelve Data (yalnızca ABD)", f"Anahtar {key}", "Ücretsiz plan, kişisel kullanım; Colab'a yüklenemez"),
        ("TCMB duyuruları", "Ücretsiz", "Ayar dosyasından açılır, kaynak gösterilir"),
    ]
    entry = queries.freshness(f.db, ws.market)
    if entry and not ws.demo and ws.market == "BIST":
        rows[0] = ("Borsa İstanbul fiyatları", "İçe aktarıldı", "Kendi izinli dosyanız")
    st.header("Sağlayıcılar")
    table = pd.DataFrame(rows, columns=["name", "state", "note"])
    ui.table(table, {"name": ("Kaynak", None), "state": ("Durum", None), "note": ("Not", None)}, key="providers")
    st.header("Verinin güncelliği")
    if entry is None:
        ui.empty("Kayıtlı veri yok", "Aşağıdan izinli bir klasör seçebilirsiniz.")
    else:
        source = source_of(f.db, ws.market) or {}
        kinds = {"klasor": "kendi klasörünüz", "twelve_data": "Twelve Data"}
        ui.strip(
            [
                ("Son seans", queries.day(entry["last_session"]), entry["name"], "small"),
                ("Kayıt tarihi", queries.day(entry["registered_at"]), "", "small"),
                ("Kaynak", "sentetik" if ws.demo else kinds.get(source.get("kind", ""), "bilinmiyor"), "", "small"),
            ]
        )
    if f.context is not None:
        context = f.context
        st.header("Bu veri neye yeter?")
        _readiness(f.remember("readiness", lambda: check_data(context.data)), "stored")
    if ws.demo:
        return
    st.header("İzinli veri ekleme")
    st.markdown(
        "1. Yazılı izinle aldığınız geçmiş veriyi CSV veya Parquet dosyası olarak hazırlayın.\n"
        "2. Dosyaları ve izin bilgisini içeren `dataset.toml` dosyasını `var/datasets` içinde bir klasöre koyun.\n"
        "3. Klasörü önce denetleyin, eksikleri giderin, sonra içe aktarın."
    )
    with st.expander("Gerekli dosyalar ve sütunlar"):
        ui.table(pd.DataFrame(_files()), _FILE_COLUMNS, key="files")
        st.caption(
            f"Eğitim için en az {MIN_TRAINING_SHARES} hisse ve {SESSIONS_NEEDED} seans, güvenilir araştırma için "
            f"{RESEARCH_SHARES} hisse ve {RESEARCH_SESSIONS} seans gerekir. Biçim: docs/data/import.md"
        )
    if st.button("Boş şablon klasörü oluştur", icon=":material/create_new_folder:"):
        try:
            ui.flash(actions.make_template(ws))
        except Exception as problem:
            ui.flash(ui.explain(problem), "error")
        st.rerun()
    folders = actions.data_folders(ws)
    if not folders:
        ui.empty("Hazır klasör yok", "var/datasets içinde dataset.toml dosyası olan bir klasör bulunamadı.")
        return
    chosen = st.selectbox("Klasör", folders)
    if st.button("Klasörü denetle", icon=":material/fact_check:", disabled=JOBS.busy):
        try:
            with st.spinner("Dosyalar okunuyor ve denetleniyor"):
                st.session_state["judged"] = (chosen, *actions.judge_data(ws, chosen))
        except Exception as problem:
            st.session_state.pop("judged", None)
            ui.error(ws, problem)
            st.caption("Klasör okunamadı; hiçbir şey kaydedilmedi. dataset.toml içinde boş bırakılan alan olmamalı.")
    name, result, details = st.session_state.get("judged", ("", None, {}))
    if result is not None and name == chosen:
        rows = ", ".join(f"{file} {number(count, 0)}" for file, count in details["tables"].items())
        st.text(f"Satır sayıları: {rows}. Hatalı olduğu için alınmayacak fiyat satırı: {details['left_out']}")
        _readiness(result, "folder")
    if st.button("Klasörü kaynak yap ve içe aktar", disabled=JOBS.busy or running(ws)):
        text = (
            f"{chosen} klasörü, içinde yazan pazarın kaynağı olacak ve veriler içe aktarılacak. "
            "Bu veriyi kullanma izniniz olduğunu onaylıyorsunuz."
        )
        ui.ask(ws, "Veri içe aktarma", text, "İçe aktar", lambda show: actions.choose_data(ws, chosen, show), job=True)


_FILE_COLUMNS = {"name": ("Dosya", None), "need": ("Gerekli mi", None), "columns": ("Sütunlar", None)}
_NEEDS = {
    "instruments": "Zorunlu",
    "daily_prices": "Zorunlu",
    "trading_calendar": "İsteğe bağlı; yerine builtin_calendar yazılabilir",
    "corporate_actions": "Eğitim için zorunlu",
    "index_membership": "Araştırma için zorunlu",
    "market_segments": "BIST araştırması için zorunlu",
    "price_limits": "BIST araştırması için zorunlu",
}


def _files() -> List[Dict[str, str]]:
    return [{"name": name, "need": need, "columns": ", ".join(csv_columns(name))} for name, need in _NEEDS.items()]


def _readiness(result: Readiness, key: str) -> None:
    """Show what the data are good for, and every check behind it."""
    ui.strip(
        [
            (
                title,
                "Yeterli" if result.reached(level) else "Yetersiz",
                "",
                "small" if result.reached(level) else "warn small",
            )
            for level, title in LEVEL_TITLES.items()
        ]
    )
    ui.items([(LEVEL_TITLES[level], note) for level, note in LEVEL_NOTES.items()], "")
    rows = [
        {"level": LEVEL_TITLES[c.level], "title": c.title, "state": c.state, "detail": c.detail} for c in result.checks
    ]
    columns = {
        "title": ("Denetim", None),
        "state": ("Durum", None),
        "detail": ("Açıklama", None),
        "level": ("Gerektiren", None),
    }
    ui.table(pd.DataFrame(rows), columns, key=f"readiness-{key}")


def _settings(f: Frame) -> None:
    ws = f.ws
    if ws.demo:
        ui.empty("Demo sabit ayarlarla çalışır", "Ayarları değiştirmek için gerçek veri moduna geçin.")
        return
    current = actions.current_settings(ws)[ws.market]
    st.caption(f"Yeni ayarlar yalnızca bundan sonra açılan portföy sürümlerinde geçerlidir. {COST_NOTE}")
    names = list(PROFILES)
    profile = st.selectbox(
        "Risk profili", names, index=names.index(current.risk.name), format_func=lambda name: _PROFILES[name]
    )
    base = current.risk if profile == current.risk.name else PROFILES[profile]
    with st.form("settings"):
        first, second, third = st.columns(3)
        entries: Dict[str, Any] = {
            "baslangic_sermayesi": first.number_input(
                f"Başlangıç sermayesi ({ws.currency})", 1_000.0, 1e9, float(current.costs.capital), 1_000.0
            ),
            "komisyon": _percent(second, "Komisyon (%)", current.costs.commission, 5.0, 3),
            "kayma": _percent(third, "Kayma (%)", current.costs.slippage, 5.0, 3),
        }
        columns = st.columns(3)
        limits: Dict[str, Any] = {"profil": profile}
        for place, (name, (field, title)) in enumerate(_LIMITS.items()):
            limits[name] = _percent(columns[place % 3], title, getattr(base, field), 100.0, 1, key=f"{profile}-{name}")
        limits["azami_hacim_payi"] = base.max_participation
        entries["temel_filtre"] = st.selectbox(
            "Temel filtre", FUNDAMENTAL_FILTERS, index=FUNDAMENTAL_FILTERS.index(current.fundamental_filter),
            format_func={"yok": "Yok", "pozitif_kar": "Yalnızca net kârı pozitif şirketler"}.__getitem__,
        )  # fmt: skip
        entries["otomatik_guncelleme"] = st.checkbox("Bot fiyatları kendisi güncellesin", current.auto_update)
        entries["etkin"] = st.checkbox("Bu pazar etkin", current.active)
        entries["risk"] = limits
        if st.form_submit_button("Ayarları kaydet", type="primary"):
            text = f"{ws.market} ayarları değişecek. Eski ayar dosyası yedeklenir; çalışan portföyler etkilenmez."
            act = lambda phrase: actions.save_settings(ws, entries, phrase)  # noqa: E731
            ui.ask(ws, "Ayarları kaydet", text, "Kaydet", act, phrase=True)
    if f.portfolios:
        st.header("Yeni strateji sürümü")
        titles = {strategy.name: strategy.title for strategy in STRATEGIES}
        name = st.selectbox("Strateji", list(titles), format_func=titles.__getitem__)
        if st.button("Yeni sürüm başlat", disabled=JOBS.busy or running(ws)):
            text = (
                f"{titles[name]} portföyü kapanır ve güncel ayarlarla başlangıç sermayesinden yeniden açılır. "
                "Eski sonuçlar silinmez. 126 seanslık sayaç sıfırdan başlar."
            )
            act = lambda phrase: actions.new_version(ws, name, phrase)  # noqa: E731
            ui.ask(ws, "Yeni sürüm", text, "Yeni sürüm başlat", act, phrase=True)


def _percent(place: Any, title: str, value: float, most: float, digits: int, *, key: Any = None) -> float:
    shown = place.number_input(title, 0.0, most, round(100 * value, 6), 10.0**-digits, format=f"%.{digits}f", key=key)
    return round(shown / 100, 8)


def _logs(f: Frame) -> None:
    ws = f.ws
    st.caption("Anahtar, sohbet numarası ve benzeri gizli bilgiler gösterilmeden önce silinir.")
    for title, name in (("Bot günlüğü", "bot.log"), ("Botun son çıktısı", OUTPUT)):
        st.subheader(title)
        path = ws.folder / name
        if path.is_file() and path.stat().st_size:
            with path.open("rb") as stream:
                stream.seek(max(0, path.stat().st_size - _LOG_BYTES))
                text = stream.read().decode("utf-8", errors="replace")
            st.code("\n".join(redact(text, ws.env_file).splitlines()[-200:]), language=None, height=320)
        else:
            ui.empty("Kayıt yok", "Bot başlatıldığında burada görünür.")
    st.subheader("Denetim kaydı")
    log = queries.audit(f.db)
    if len(log):
        log["detail"] = [redact(text, ws.env_file) for text in log["detail"]]
        log["at"] = [local_time(moment) for moment in log["at"]]
    columns = {"at": ("Zaman", None), "actor": ("Kim", None), "action": ("İşlem", None), "detail": ("Ayrıntı", None)}
    ui.table(log, columns, key="audit")
