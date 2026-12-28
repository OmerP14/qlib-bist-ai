"""The page that Streamlit runs. Start it with ``panel.cmd``, not directly."""

import os
from typing import Callable, Dict, List, Optional, Tuple

import streamlit as st

from qlib_bist.dashboard import ui
from qlib_bist.dashboard.actions import make_demo
from qlib_bist.dashboard.frame import Frame, halt_button, running, state_strip, warnings
from qlib_bist.dashboard.jobs import JOBS
from qlib_bist.dashboard.theme import ICON, LOGO, MODE_VARIABLE, NAME
from qlib_bist.dashboard.views import compare, lab, messages, news, overview, portfolio, risk, scanner, stock, system
from qlib_bist.dashboard.workspace import MODES, Workspace

# address -> group, title, icon, content
PAGES: Dict[str, Tuple[str, str, str, Callable[[Frame], None]]] = {
    "genel-bakis": ("Piyasa", "Genel Bakış", "monitoring", overview.show),
    "tarayici": ("Piyasa", "Piyasa Tarayıcı", "table_rows", scanner.show),
    "hisse": ("Piyasa", "Hisse Analizi", "candlestick_chart", stock.show),
    "haberler": ("Piyasa", "Haberler ve KAP", "newspaper", news.show),
    "portfoy": ("Portföy", "Sanal Portföy", "account_balance_wallet", portfolio.show),
    "karsilastirma": ("Portföy", "Strateji Karşılaştırma", "compare_arrows", compare.show),
    "risk": ("Portföy", "Risk Merkezi", "shield", risk.show),
    "laboratuvar": ("Araştırma", "Yapay Zekâ Laboratuvarı", "science", lab.show),
    "bildirimler": ("Sistem", "Bildirimler", "notifications", messages.show),
    "sistem": ("Sistem", "Ayarlar ve Sistem", "settings", system.show),
}


def _mode() -> str:
    """Return the title of the chosen mode; at first the one in the address or from the launcher."""
    if st.session_state.get("mode") not in {mode.title for mode in MODES.values()}:
        wanted = st.query_params.get("mod") or os.environ.get(MODE_VARIABLE, "")
        st.session_state["mode"] = MODES[wanted if wanted in MODES else "bist"].title
    return st.session_state["mode"]


def _demo_ready(ws: Workspace) -> bool:
    if JOBS.busy and JOBS.last is not None and JOBS.last.title == "Demo hazırlığı":
        ui.mode_note(ws, [])
        ui.empty("Demo hazırlanıyor", "Uydurma fiyatlar baştan oynatılıyor; yaklaşık yarım dakika sürer.")
        st.skeleton(height=320)
        return False
    if not ws.file.is_file():
        ui.mode_note(ws, [])
        ui.empty("Demo henüz hazırlanmadı", "Hazırlık yaklaşık yarım dakika sürer ve gerçek kayıtlara dokunmaz.")
        if st.button("Demoyu hazırla", type="primary", icon=":material/play_circle:"):
            ui.background(ws, "Demo hazırlığı", lambda show: make_demo(ws, show))
        return False
    return True


def render(address: str, ws: Optional[Workspace] = None) -> None:
    """Show one page."""
    _, title, _, content = PAGES[address]
    st.session_state["mode"] = _mode()
    heading, chooser = st.columns([3, 4], vertical_alignment="center")
    heading.title(title, anchor=False)
    with chooser.container(horizontal_alignment="right"):
        shown = st.segmented_control(
            "Veri modu", [mode.title for mode in MODES.values()], default=st.session_state["mode"],
            label_visibility="collapsed", key=f"mode-{address}-{st.session_state['mode']}",
        )  # fmt: skip
    if shown and shown != st.session_state["mode"]:
        st.session_state["mode"] = shown
        st.rerun()
    mode = next(mode for mode in MODES.values() if mode.title == st.session_state["mode"])
    if st.query_params.get("mod") != mode.key:
        st.query_params["mod"] = mode.key
    ws = ws or Workspace(mode)
    # Containers keep their place when they are empty, so that a message does not reset the open tab below it.
    with st.container():
        ui.job_panel()
    with st.container():
        ui.show_flash(ws)
    if mode.demo and not _demo_ready(ws):
        return
    try:
        with ws.open() as db:
            frame = Frame(ws, db)
            state_strip(frame)
            with st.container():
                warnings(frame)
            _side(frame)
            content(frame)
    except Exception as problem:  # never a traceback in the page
        ui.error(ws, problem)


def _side(frame: Frame) -> None:
    with st.sidebar:
        if frame.ws.demo:
            ui.html('<div class="q-demo"><b>SENTETİK DEMO</b></div>')
        else:
            state = "Panelde bir iş sürüyor" if JOBS.busy else f"Bot {'çalışıyor' if running(frame.ws) else 'kapalı'}"
            st.caption(f"{state}. {ui.DISCLAIMER}")
        halt_button(frame, "side")


def main() -> None:
    st.set_page_config(page_title=NAME, page_icon=ICON, layout="wide")
    ui.style_page()

    def page(address: str) -> Callable[[], None]:
        return lambda: render(address)

    groups: Dict[str, List[st.Page]] = {}  # type: ignore[valid-type]
    for address, (group, title, icon, _) in PAGES.items():
        groups.setdefault(group, []).append(
            st.Page(
                page(address),
                title=title,
                icon=f":material/{icon}:",
                url_path=address,
                default=address == "genel-bakis",
            )
        )
    st.logo(LOGO, size="large")
    st.navigation(groups).run()


if __name__ == "__main__":
    main()
