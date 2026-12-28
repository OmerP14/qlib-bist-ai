"""Colours, type and page style. The series colours were checked for colour-blind readers on the chart surface."""

from typing import Dict

import plotly.graph_objects as go

GROUND, PANEL, RAISED, LINE = "#0c1524", "#111b2b", "#18253a", "#26364f"
INK, SOFT, FAINT = "#e4ebf5", "#a3b2c9", "#7d8da6"
ACCENT, WARNING, DANGER = "#6ea8ff", "#f2b84b", "#ef5350"
UP, DOWN = "#26a69a", "#ef5350"  # always shown with a sign as well
# Fixed for every strategy, in the order of ``STRATEGIES``; never by rank.
SERIES: Dict[str, str] = dict(
    zip(
        ("al_ve_tut", "esit_agirlik", "momentum", "hareketli_ortalama", "rastgele_orman", "ridge"),
        ("#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#9085e9"),
    )
)
NAME = "QLIB BIST AI"
MODE_VARIABLE = "QLIB_BIST_PANEL"  # mode at the start, set by the launcher
LOGO = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="190" height="30" viewBox="0 0 190 30">'
    f'<path d="M7 3v24M17 7v20" stroke="{SOFT}" stroke-width="1.6"/><rect x="3" y="9" width="8" height="11" fill="{UP}"/>'
    f'<rect x="13" y="12" width="8" height="10" fill="{WARNING}"/><text x="32" y="21.5" font-family="Bahnschrift, Segoe UI, '
    f'sans-serif" font-size="18" font-weight="600" fill="{INK}">QLIB BIST AI</text></svg>'
)
ICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
    f'<path d="M7 1v22M17 4v19" stroke="#8aa" stroke-width="1.6"/><rect x="3" y="7" width="8" height="10" fill="{UP}"/>'
    f'<rect x="13" y="9" width="8" height="9" fill="{WARNING}"/></svg>'
)
NUMBERS = 'Bahnschrift, "DIN Alternate", "Segoe UI", sans-serif'
TEXT = '"Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif'

# Given to Streamlit when it starts; see ``__main__``.
OPTIONS = {
    "theme.base": "dark",
    "theme.primaryColor": ACCENT,
    "theme.backgroundColor": GROUND,
    "theme.secondaryBackgroundColor": PANEL,
    "theme.textColor": INK,
    "theme.borderColor": LINE,
    "theme.baseRadius": "4px",
    "theme.baseFontSize": 14,
    "theme.font": TEXT,
    "theme.headingFont": NUMBERS,
    "theme.sidebar.backgroundColor": PANEL,
}

CSS = f"""<style>
.block-container {{ padding: 3.4rem 1.6rem 3rem; max-width: 1560px; }}
[data-testid="stSidebar"] {{ border-right: 1px solid {LINE}; }}
h1, h2, h3 {{ font-weight: 600 !important; letter-spacing: 0 !important; }}
h1 {{ font-size: 1.7rem !important; padding: 0 !important; }}
h2 {{ font-size: 1.15rem !important; padding: .9rem 0 .2rem !important; }}
[role="dialog"] h2 {{ padding: 0 !important; }}
h3 {{ font-size: 1rem !important; padding: .5rem 0 .1rem !important; }}
.q-demo {{ display: flex; flex-wrap: wrap; gap: .2rem 1rem; align-items: baseline; padding: .55rem .9rem;
  color: #1b1300; background: {WARNING}; border-radius: 4px;
  border-left: 14px solid transparent;
  background-image: linear-gradient({WARNING}, {WARNING}), repeating-linear-gradient(135deg, #1b1300 0 7px, {WARNING} 7px 14px);
  background-origin: padding-box, border-box; background-clip: padding-box, border-box; }}
.q-demo b {{ font: 700 1.05rem {NUMBERS}; }}
.q-halt {{ padding: .6rem .9rem; border-radius: 4px; background: #3a1620; border: 1px solid {DANGER}; color: #ffe3e2;
  overflow-wrap: anywhere; }}
.q-strip {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(136px, 1fr)); background: {PANEL};
  border: 1px solid {LINE}; border-radius: 4px; overflow: hidden; }}
.q-strip > div {{ padding: .6rem .85rem .65rem; box-shadow: 1px 1px 0 0 {LINE}; min-width: 0; }}
.q-strip span {{ display: block; font-size: .8rem; color: {SOFT}; }}
.q-strip b {{ display: block; font: 500 1.3rem/1.3 {NUMBERS}; font-variant-numeric: tabular-nums; color: {INK};
  overflow-wrap: anywhere; }}
.q-strip b.small {{ font-size: 1.02rem; line-height: 1.6; }}
.q-strip i {{ display: block; font-style: normal; font-size: .8rem; color: {FAINT}; }}
.up {{ color: #45c4b5 !important; }} .down {{ color: #ff8583 !important; }} .warn {{ color: {WARNING} !important; }}
.q-empty {{ border: 1px dashed {LINE}; border-radius: 4px; padding: 1.1rem 1.2rem; color: {SOFT}; max-width: 72ch; }}
.q-empty b {{ display: block; color: {INK}; font-size: 1.02rem; margin-bottom: .2rem; }}
.q-list {{ margin: 0 !important; padding: 0 !important; list-style: none; }}
.q-list li {{ margin: 0 !important; padding: .4rem 0 !important; border-bottom: 1px solid {LINE}; color: {INK}; overflow-wrap: anywhere; }}
.q-list li:last-child {{ border-bottom: 0; }}
.q-list small {{ color: {FAINT}; font-size: .8rem; display: block; }}
.q-news {{ padding: .75rem 0; border-bottom: 1px solid {LINE}; overflow-wrap: anywhere; }}
.q-news h4 {{ font: 600 1rem {TEXT}; margin: 0 0 .15rem; color: {INK}; padding: 0; }}
.q-news p {{ margin: .15rem 0; color: {SOFT}; max-width: 90ch; }}
.q-news small {{ color: {FAINT}; font-size: .8rem; }}
.q-news a {{ color: {ACCENT}; }}
.q-tag {{ display: inline-block; padding: 0 .45rem; margin-right: .3rem; border: 1px solid {LINE}; border-radius: 3px;
  font-size: .78rem; color: {SOFT}; background: {RAISED}; }}
.q-tag.synthetic {{ color: #1b1300; background: {WARNING}; border-color: {WARNING}; font-weight: 600; }}
.q-meter {{ display: grid; grid-template-columns: minmax(90px, 11rem) 1fr minmax(7.5rem, auto); gap: .3rem .7rem;
  align-items: center; padding: .22rem 0; font-size: .88rem; }}
.q-meter em {{ font-style: normal; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.q-meter div {{ height: 8px; border-radius: 2px; background: {RAISED}; position: relative; }}
.q-meter div i {{ position: absolute; inset: 0 auto 0 0; border-radius: 2px; background: {ACCENT}; }}
.q-meter div i.over {{ background: {DANGER}; }}
.q-meter div s {{ position: absolute; top: -3px; bottom: -3px; width: 2px; background: {INK}; }}
.q-meter span {{ text-align: right; font: 400 .9rem {NUMBERS}; font-variant-numeric: tabular-nums; color: {SOFT}; }}
@media (max-width: 640px) {{
  .block-container {{ padding: 4.6rem .8rem 2rem; }}
  .q-strip {{ grid-template-columns: 1fr 1fr; }}
  .q-strip b {{ font-size: 1.12rem; }}
  .q-meter {{ grid-template-columns: 6rem 1fr 7rem; }}
}}
</style>"""


def style(figure: go.Figure, height: int, *, legend: bool = True) -> go.Figure:
    """Give a figure the look of the page and Turkish numbers and dates."""
    figure.update_layout(
        height=height,
        paper_bgcolor=PANEL,
        plot_bgcolor=PANEL,
        font={"family": TEXT, "size": 12, "color": SOFT},
        margin={"l": 8, "r": 8, "t": 34 if legend else 12, "b": 8},
        separators=",.",
        hovermode="x unified",
        hoverlabel={"bgcolor": RAISED, "bordercolor": LINE, "font": {"color": INK, "family": TEXT}},
        showlegend=legend,
        legend={"orientation": "h", "y": 1.0, "yanchor": "bottom", "x": 0, "font": {"color": SOFT}},
        dragmode=False,
    )
    figure.update_xaxes(gridcolor=LINE, linecolor=LINE, zeroline=False, automargin=True)
    figure.update_yaxes(gridcolor=LINE, linecolor=LINE, zeroline=False, automargin=True, side="right")
    return figure
