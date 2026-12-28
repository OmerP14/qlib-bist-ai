"""Building blocks of the pages.

Text from outside (news, names, reasons, errors) reaches the page only through
functions that escape it: HTML in ``html`` and Markdown in ``plain``. A picture in
a headline would otherwise be loaded from the internet, or a link disguised.
"""

import html as _html
import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import pandas as pd
import streamlit as st

from qlib_bist.paper_trading.reports import number, percent
from qlib_bist.security.secrets import redact

from .actions import PHRASE
from .jobs import JOBS, TICKETS, Busy, Show, explain
from .theme import CSS
from .workspace import MODES, Workspace

_COLORS = {"up": "#45c4b5", "down": "#ff8583"}
DISCLAIMER = "Sanal para. Araştırma çıktısıdır, yatırım tavsiyesi değildir."


def html(template: str, **values: Any) -> None:
    """Show HTML of our own, with every value escaped."""
    st.html(template.format(**{name: _html.escape(str(value)) for name, value in values.items()}))


def escape(value: Any) -> str:
    return _html.escape(str(value))


def plain(text: Any) -> str:
    """Return text that Markdown shows as it is."""
    return re.sub(r"([\\`*_{}\[\]()#+\-!|<>~$:.])", r"\\\1", str(text).replace("\n", " "))


def link(address: str, title: str) -> str:
    """Return a link as HTML, or nothing if the address is not a plain https address."""
    if not re.fullmatch(r"https://[^\s\"'<>]{4,500}", address or ""):
        return ""
    return f'<a href="{escape(address)}" target="_blank" rel="noopener noreferrer">{escape(title)}</a>'


def signed(value: Optional[float], digits: int = 2) -> str:
    """Write a change with its sign."""
    if value is None or value != value:
        return "yok"
    return f"{'+' if value > 0 else '−' if value < 0 else ''}%{number(abs(value) * 100, digits)}"


def signed_amount(value: Optional[float], currency: str) -> str:
    if value is None or value != value:
        return "yok"
    return f"{'+' if value > 0 else '−' if value < 0 else ''}{number(abs(value))} {currency}"


def direction(value: Optional[float]) -> str:
    return "" if value is None or value != value or value == 0 else "up" if value > 0 else "down"


def strip(cells: Sequence[Tuple[str, str, str, str]]) -> None:
    """Show a row of figures: label, value, note, and one of the classes up, down, warn and small."""
    parts = [
        f'<div><span>{escape(label)}</span><b class="{escape(kind)}">{escape(value)}</b><i>{escape(note)}</i></div>'
        for label, value, note, kind in cells
    ]
    st.html(f'<div class="q-strip">{"".join(parts)}</div>')


def empty(title: str, text: str) -> None:
    html('<div class="q-empty"><b>{title}</b>{text}</div>', title=title, text=text)


def items(rows: Iterable[Tuple[str, str]], nothing: str) -> None:
    """Show a list of texts with a small note each."""
    parts = [f"<li>{escape(text)}<small>{escape(note)}</small></li>" for text, note in rows]
    st.html(f'<ul class="q-list">{"".join(parts) or f"<li>{escape(nothing)}</li>"}</ul>')


def meters(rows: Iterable[Tuple[str, float, float]], *, least: Sequence[str] = ()) -> None:
    """Show used shares against their limits. ``least``: titles whose limit is a minimum."""
    parts = []
    for title, value, limit in rows:
        top = max(value, limit, 0.01) * 1.15
        over = " class='over'" if (value < limit if title in least else value > limit) else ""
        word = "en az" if title in least else "sınır"
        parts.append(
            f'<div class="q-meter"><em title="{escape(title)}">{escape(title)}</em><div>'
            f'<i{over} style="width:{max(0.0, value) / top * 100:.1f}%"></i><s style="left:{limit / top * 100:.1f}%"></s></div>'
            f"<span>{escape(percent(value, 1))} / {word} {escape(percent(limit, 0))}</span></div>"
        )
    st.html("".join(parts))


Format = Callable[[Any], str]
AMOUNT: Format = lambda v: "–" if pd.isna(v) else number(v)  # noqa: E731
WHOLE: Format = lambda v: "–" if pd.isna(v) else number(v, 0)  # noqa: E731
SHARE: Format = lambda v: "–" if pd.isna(v) else percent(v)  # noqa: E731
CHANGE: Format = lambda v: "–" if pd.isna(v) else signed(v)  # noqa: E731
ONE: Format = lambda v: "–" if pd.isna(v) else number(v, 1)  # noqa: E731
DAY: Format = lambda v: (  # noqa: E731
    "–" if v is None or v != v or not str(v) else ".".join(reversed(str(v)[:10].split("-")))
)


def table(
    frame: pd.DataFrame,
    columns: Mapping[str, Tuple[str, Optional[Format]]],
    *,
    key: str,
    height: Optional[int] = None,
    nothing: str = "Kayıt yok.",
) -> None:
    """Show chosen columns under Turkish titles. Sorting uses the numbers, not their text."""
    if not len(frame):
        empty(nothing, "")
        return
    shown = frame[[name for name in columns if name in frame]].rename(columns={n: t for n, (t, _) in columns.items()})
    formats = {title: form for name, (title, form) in columns.items() if form is not None and name in frame}
    changes = [title for title, form in formats.items() if form is CHANGE]
    styled = shown.reset_index(drop=True).style.format(formats, na_rep="–")
    if changes:
        styled = styled.map(lambda v: f"color: {_COLORS[direction(v)]}" if direction(v) else "", subset=changes)
    size: Dict[str, Any] = {} if height is None else {"height": height}
    st.dataframe(styled, hide_index=True, width="stretch", key=key, placeholder="–", **size)


# Messages, confirmations and slow work


def style_page() -> None:
    st.html(CSS)


def flash(text: str, kind: str = "success") -> None:
    """Show a message after the next run of the page."""
    st.session_state["flash"] = (kind, text)


def show_flash(ws: Workspace) -> None:
    kind, text = st.session_state.pop("flash", (None, ""))
    if kind:
        {"success": st.success, "error": st.error}[kind](plain(redact(text, ws.env_file)))


def error(ws: Workspace, problem: Exception) -> None:
    st.error(plain(redact(explain(problem), ws.env_file)))


def background(ws: Workspace, title: str, work: Callable[[Show], None]) -> None:
    """Start slow work once; its progress is shown on every page."""
    try:
        JOBS.start(title, work, clean=lambda text: redact(text, ws.env_file))
    except Busy as problem:
        flash(str(problem), "error")
    st.rerun()


def ask(
    ws: Workspace,
    title: str,
    text: str,
    button: str,
    act: Callable[..., Any],
    *,
    phrase: bool = False,
    reason: bool = False,
    job: bool = False,
) -> None:
    """Open a dialog; ``act`` runs at most once, after the user has confirmed.

    ``act`` gets the typed ``reason`` and ``phrase`` as keywords if they are asked for. With ``job`` it gets a
    function that shows progress and runs in the background.
    """

    def content(ticket: str) -> None:
        st.markdown(plain(text))
        given: Dict[str, str] = {}
        if reason:
            given["reason"] = st.text_input("Neden", max_chars=300, key=f"reason-{ticket}")
        if phrase:
            given["phrase"] = st.text_input(f"Onaylamak için {PHRASE} yazın", key=f"phrase-{ticket}")
        left, right = st.columns(2)
        if right.button("Vazgeç", key=f"no-{ticket}", width="stretch"):
            st.rerun()
        if not left.button(button, type="primary", key=f"yes-{ticket}", width="stretch"):
            return
        if phrase and given["phrase"].strip() != PHRASE:
            st.error(f"Onay sözcüğü eşleşmiyor. Tam olarak {PHRASE} yazın.")
            return
        if reason and len(given["reason"].strip()) < 3:
            st.error("Bir neden yazın.")
            return
        if not TICKETS.use(ticket):
            st.rerun()  # a second click on the same dialog
        if job:
            background(ws, title, lambda show: act(show, **given))
        try:
            flash(str(act(**given)))
        except Exception as problem:
            flash(explain(problem), "error")
        st.rerun()

    st.dialog(title)(content)(TICKETS.issue())


@st.fragment(run_every=1.0)
def _progress() -> None:
    job = JOBS.last
    if job is None or not job.running:
        st.rerun(scope="app")
        return
    with st.status(f"{job.title} sürüyor", state="running", expanded=True):
        for message in job.messages[-4:] or ["Başlatıldı."]:
            st.text(message)


def job_panel() -> None:
    """Show the slow job of the dashboard, if there is one."""
    job = JOBS.last
    if job is None:
        return
    if job.running:
        _progress()
        return
    title = f"{job.title} tamamlanamadı" if job.failed else f"{job.title} tamamlandı"
    with st.status(title, state="error" if job.failed else "complete", expanded=True):
        for message in job.messages[-12:] or ["Sonuç bildirilmedi."]:
            st.text(message)
        if st.button("Kapat", key="dismiss-job"):
            JOBS.dismiss()
            st.rerun()


def mode_note(ws: Workspace, labels: List[str]) -> None:
    """Say on every page what kind of data it shows."""
    if ws.demo:
        html(
            '<div class="q-demo"><b>SENTETİK DEMO</b><span>{text}</span></div>',
            text="Fiyatlar, şirketler, haberler ve sonuçlar uydurmadır; hiçbir piyasayı yansıtmaz.",
        )
    elif labels:
        with st.expander(f"Bu verinin sınırları ({len(labels)})"):
            items([(label, "") for label in labels], "")


def switch(mode: str) -> None:
    st.session_state["mode"] = MODES[mode].title
    st.rerun()
