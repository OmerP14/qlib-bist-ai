"""What every page has in common: the mode, its data, the warnings and the controls."""

from dataclasses import dataclass, field
from datetime import date
from functools import cached_property
from typing import Any, Callable, Dict, List, Optional, Tuple

import streamlit as st

from qlib_bist.paper_trading import scheduler
from qlib_bist.paper_trading.database import Database
from qlib_bist.paper_trading.engine import ALL
from qlib_bist.paper_trading.market import DATA_UNAVAILABLE, MarketContext
from qlib_bist.paper_trading.monitoring import obstacles, started
from qlib_bist.paper_trading.reports import KINDS, build_report

from . import actions, queries, ui
from .jobs import JOBS
from .workspace import Workspace


@st.cache_resource(max_entries=4, show_spinner="Fiyatlar yükleniyor")
def _load(key: Tuple[str, ...], _ws: Workspace) -> Optional[MarketContext]:
    with _ws.open() as db:
        return _ws.context(db)


@st.cache_data(max_entries=64, show_spinner="Hesaplanıyor")
def _remember(name: str, key: Tuple[str, ...], _compute: Callable[[], Any]) -> Any:
    return _compute()


@dataclass
class Frame:
    """One run of one page."""

    ws: Workspace
    db: Database
    problems: List[str] = field(default_factory=list)

    @cached_property
    def context(self) -> Optional[MarketContext]:
        """The prices, or ``None`` if there are none that may be used."""
        try:
            return _load(self.ws.data_key(self.db), self.ws)
        except (OSError, ValueError, RuntimeError) as problem:
            self.problems.append(str(problem))
            return None

    @cached_property
    def moment(self) -> Any:
        return self.ws.moment(self.db, self.ws.market)

    def remember(self, name: str, compute: Callable[[], Any]) -> Any:
        """Calculate something once per state of the data."""
        return _remember(name, self.ws.version(self.db), compute)

    @cached_property
    def report(self) -> Dict[str, Any]:
        """The daily report of the bot, as data."""

        def compute() -> Dict[str, Any]:
            models = self.ws.folder / "modeller"
            return build_report(self.db, self.ws.clock, self.moment, context=self.context, models=models).to_dict()

        return self.remember("report", compute)

    @cached_property
    def portfolios(self) -> List[Dict[str, Any]]:
        return queries.portfolios(self.db, self.ws.market)

    def choose(self, key: str) -> Optional[Dict[str, Any]]:
        """Let the user pick a portfolio. The choice is kept from page to page; none is preselected for its profit."""
        rows = {row["title"]: row for row in self.portfolios}
        if not rows:
            return None
        kept = st.session_state.get("portfolio")
        titles = list(rows)
        title = st.selectbox(
            "Portföy",
            titles,
            index=titles.index(kept) if kept in titles else 0,
            key=f"pick-{key}-{self.ws.mode.key}",
            width=380,
        )
        st.session_state["portfolio"] = title
        return rows[title]


def running(ws: Workspace) -> bool:
    """Return whether the bot runs. Not asked while it starts, because asking takes its lock for a moment."""
    return not ws.demo and not JOBS.busy and scheduler.is_running(ws.folder)


def state_strip(f: Frame) -> None:
    """Show the market, the data and the bot in one row."""
    ws, clock = f.ws, f.ws.clock
    market = clock.status(f.moment)
    if f.context is None:
        data, note, kind = DATA_UNAVAILABLE, "izinli fiyat verisi yok", "warn small"
    else:
        behind = clock.between(f.context.last_session, clock.latest_ready(f.moment))
        data, kind = queries.day(f.context.last_session), "warn small" if behind > 0 else "small"
        note = "güncel" if behind <= 0 else f"{behind} seans geride"
    halted = queries.halts(f.db, ws.market)
    if ws.demo:
        bot, about = "Demo", "canlı bot değildir"
    elif JOBS.busy:
        bot, about = "Meşgul", JOBS.last.title if JOBS.last else ""
    else:
        on = running(ws)
        bot, about = ("Çalışıyor", "günlük işleri izliyor") if on else ("Kapalı", "yeni karar verilmez")
    stop = ("Etkin", f"{len(halted)} kayıt", "down small") if halted else ("Yok", "emirlere izin var", "small")
    ui.strip(
        [
            (f"Piyasa ({ws.market})", market[:1].upper() + market[1:], queries.day(f.moment), "small"),
            ("Son fiyat seansı", data, note, kind),
            ("Bot", bot, about, "small"),
            ("Acil durdurma", *stop),
        ]
    )


def warnings(f: Frame) -> None:
    ws = f.ws
    ui.mode_note(ws, f.context.labels if f.context else [])
    for problem in f.problems:
        ui.error(ws, ValueError(problem))
    for row in queries.halts(f.db, ws.market):
        if row["scope"] == ALL or ws.market:
            ui.html(
                '<div class="q-halt"><b>Acil durdurma: {title}.</b> {reason}</div>',
                title=row["title"],
                reason=row["reason"],
            )


def unavailable(f: Frame) -> None:
    """Explain what to do without prices. Nothing is ever shown instead of them."""
    if f.ws.market == "BIST":
        ui.empty(
            f"{DATA_UNAVAILABLE}: izinli BIST fiyat verisi yok",
            "Gerçek veri gelene kadar bu alan boş kalır; yerine uydurma veya ABD verisi konmaz. Veri izni için "
            "docs/data/bist-basvuru-rehberi.md dosyasındaki e-postayı gönderin. İzinli dosyanız varsa "
            "Ayarlar ve Sistem sayfasından içe aktarın.",
        )
    else:
        ui.empty(
            f"{DATA_UNAVAILABLE}: ABD verisi içe aktarılmamış",
            "Ayarlar ve Sistem sayfasındaki Veri sekmesinden kayıtlı bir klasör seçin.",
        )
    if f.ws.market == "BIST" and st.button("Sentetik demoya geç", key="to-demo"):
        ui.switch("demo")


def no_portfolios(f: Frame, key: str) -> None:
    """Explain why there are no portfolios, and offer to start them if the data allow it."""
    if f.context is None:
        unavailable(f)
        return
    ui.empty(
        "Sanal izleme başlatılmadı",
        "Veri var, ama portföyler yalnızca sizin yazılı onayınızla açılır. Seans sayacı da o zaman başlar.",
    )
    ws, context = f.ws, f.context
    if ws.demo or started(f.db, ws.market):
        return
    found = f.remember("obstacles", lambda: obstacles(f.db, context, f.moment))
    ui.items([(text, "") for text in found], "Verinin izlemeye engel bir eksiği görünmüyor.")
    if st.button("Sanal izlemeyi başlat", key=f"{key}-begin", type="primary", disabled=bool(found) or JOBS.busy):
        text = (
            f"{ws.market} için altı sanal portföy açılır ve 126 seanslık sayaç başlar. Para sanaldır. "
            "Seansların sayılması için bot her gün çalışmalıdır; kaçırılan seans sayılmaz."
        )
        act = lambda show, phrase: actions.begin_monitoring(ws, show, phrase)  # noqa: E731
        ui.ask(ws, "Sanal izlemeyi başlat", text, "Başlat", act, phrase=True, job=True)


def controls(f: Frame, key: str) -> None:
    """The buttons for the bot and its daily work."""
    ws = f.ws
    if ws.demo:
        st.caption("Bu düğmeler yalnızca demonun kendi kayıtlarını kullanır. Canlı bot demo verisiyle çalışmaz.")
        left, right, _ = st.columns([1, 1, 2])
        if left.button("Demoyu yeniden hazırla", key=f"{key}-demo", icon=":material/refresh:", width="stretch"):
            ui.background(ws, "Demo hazırlığı", lambda show: actions.make_demo(ws, show))
        report_button(f, right, key)
        return
    busy, on = JOBS.busy, running(ws)
    first, second, third, fourth = st.columns(4)
    if on:
        if first.button("Botu durdur", key=f"{key}-stop", icon=":material/stop_circle:", width="stretch"):
            text = "Bot, süren işi bitirip kapanır. Kayıtlar ve bekleyen sanal emirler korunur."
            ui.ask(ws, "Botu durdur", text, "Botu durdur", lambda: actions.stop_bot(ws))
    elif first.button(
        "Botu başlat", key=f"{key}-start", icon=":material/play_circle:", width="stretch", disabled=busy, type="primary"
    ):
        text = (
            "Bot ayrı bir program olarak arka planda başlar ve panel kapansa da sürer. Her seans sonunda veriyi "
            "günceller, sanal emir üretir ve rapor yazar. Gerçek emir göndermez. Bilgisayar kapanınca durur."
        )
        ui.ask(ws, "Botu başlat", text, "Botu başlat", lambda show: actions.start_bot(ws, show), job=True)
    if second.button(
        "Döngüyü çalıştır", key=f"{key}-cycle", icon=":material/sync:", width="stretch", disabled=busy or on,
        help="Bot çalışırken gerekmez. Tamamlanmış bir seans ikinci kez işlenmez.",
    ):  # fmt: skip
        text = (
            f"{ws.market} için zamanı gelmiş günlük işler bir kez çalışır: veri, sinyal, sanal emir, değerleme, rapor."
        )
        ui.ask(ws, "Döngüyü çalıştır", text, "Çalıştır", lambda show: actions.run_cycle(ws, show), job=True)
    if third.button(
        "Veriyi güncelle", key=f"{key}-data", icon=":material/download:", width="stretch", disabled=busy or on
    ):
        ui.background(ws, "Veri güncelleme", lambda show: actions.update_data(ws, show))
    report_button(f, fourth, key)


def report_button(f: Frame, place: Any, key: str) -> None:
    kind = place.selectbox(
        "Rapor türü", list(KINDS), format_func=lambda k: KINDS[k][0], key=f"{key}-kind", label_visibility="collapsed"
    )
    if place.button("Rapor üret", key=f"{key}-report", icon=":material/description:", width="stretch"):
        try:
            path = actions.make_report(f.ws, kind=kind)
            st.session_state["report-file"] = (f.ws.mode.key, path.name, path.read_text(encoding="utf-8"))
        except Exception as problem:
            ui.error(f.ws, problem)
    mode, name, text = st.session_state.get("report-file", ("", "", ""))
    if mode == f.ws.mode.key:
        place.download_button("Raporu indir", text, file_name=name, mime="text/markdown", key=f"{key}-get")


def halt_button(f: Frame, key: str, place: Any = st) -> None:
    if any(row["scope"] == ALL for row in queries.halts(f.db, f.ws.market)):
        return
    if place.button("Acil durdur", key=f"{key}-halt", icon=":material/emergency_home:", width="stretch"):
        text = (
            "Tüm sanal portföyler durur ve bekleyen sanal emirler iptal edilir. Pozisyonlar satılmaz. "
            "Durdurma yalnızca sizin yazılı onayınızla kalkar."
        )
        ui.ask(
            f.ws, "Acil durdurma", text, "Durdur", lambda reason, phrase: actions.halt(f.ws, reason, phrase),
            phrase=True, reason=True,
        )  # fmt: skip


def since(day: Any) -> str:
    return queries.day(str(day) if isinstance(day, date) else day)
