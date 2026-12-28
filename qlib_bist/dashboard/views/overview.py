"""Genel Bakış."""

import streamlit as st

from qlib_bist.paper_trading.reports import number

from .. import charts, queries, ui
from ..frame import Frame, controls, unavailable


def show(f: Frame) -> None:
    ws = f.ws
    if not f.portfolios:
        (
            unavailable(f)
            if f.context is None
            else ui.empty("Henüz sanal portföy yok", "Veri hazır. İlk döngü çalışınca altı araştırma portföyü açılır.")
        )
        st.header("Kontroller")
        controls(f, "overview")
        return
    row = f.choose("overview")
    assert row is not None
    curve = queries.equity(f.db, row["id"])
    if not len(curve):
        ui.empty("Portföy henüz değerlenmedi", "İlk değer, bir sonraki döngüden sonra görünür.")
        controls(f, "overview")
        return
    last, (amount, change) = curve.iloc[-1], queries.daily_change(curve)
    total = last["value"] / row["capital"] - 1
    title, mark = _reference(f, row, curve)
    gap = None if mark is None else total - (mark.iloc[-1] / mark.iloc[0] - 1)
    ui.strip(
        [
            ("Portföy değeri", f"{number(last['value'])} {ws.currency}", queries.day(curve.index[-1]), ""),
            (
                "Kullanılabilir nakit",
                f"{number(last['settled_cash'])}",
                f"takasta {number(last['unsettled_cash'])}",
                "",
            ),
            ("Günlük sanal K/Z", ui.signed(change), ui.signed_amount(amount, ws.currency), ui.direction(change)),
            (
                "Toplam sanal K/Z",
                ui.signed(total),
                ui.signed_amount(last["value"] - row["capital"], ws.currency),
                ui.direction(total),
            ),
            (
                f"{title or 'Endeks'} farkı",
                ui.signed(gap),
                "getiri farkı, puan" if gap is not None else "",
                ui.direction(gap),
            ),
            (
                "Zirveden düşüş",
                ui.signed(last["drawdown"]),
                f"sınır %{100 * row['config']['risk']['max_drawdown']:.0f}",
                "",
            ),
        ]
    )
    left, right = st.columns([5, 3], gap="medium")
    with left:
        st.header("Değer gelişimi")
        other = None if mark is None else (title or "", mark)
        figure = charts.equity_chart({row["name"]: (row["title"], curve["value"])}, mark=other)
        st.plotly_chart(figure, theme=None, config=charts.CONFIG, key="overview-equity")
        st.caption(f"Başlangıç 100. Komisyon ve kayma düşülmüştür. {ui.DISCLAIMER}")
    with right:
        st.header("Son araştırma sinyalleri")
        _signals(f)
        st.header("Risk uyarıları")
        events = queries.risk_events(f.db, ws.market, limit=5)
        rows = [(e.message, f"{queries.day(e.session)}, {e.portfolio}") for e in events.itertuples()]
        ui.items(rows, "Kayıtlı uyarı yok.")
    st.header("Altı araştırma portföyü")
    _all(f)
    st.header("Sistem sağlığı")
    _health(f)
    st.header("Kontroller")
    controls(f, "overview")


def _reference(f: Frame, row: dict, curve):  # type: ignore[no-untyped-def]
    """Return the index, or buy and hold if the data contain no index."""
    if curve["benchmark"].notna().all():
        return "Endeks", curve["benchmark"]
    other = next((p for p in f.portfolios if p["name"] == queries.REFERENCE and p["id"] != row["id"]), None)
    if other is None:
        return None, None
    values = queries.equity(f.db, other["id"])["value"].reindex(curve.index)
    return (other["title"], values) if values.notna().all() else (None, None)


def _signals(f: Frame) -> None:
    models = [row for row in f.portfolios if row["model_version"]]
    if not models:
        ui.items([], "Çalışan bir yapay zekâ modeli yok.")
    for row in models:
        signals = queries.last_signals(f.db, row["id"])
        if len(signals):
            codes = ", ".join(signals.head(5)["instrument"])
            note = f"{row['title']}, {queries.day(signals['session'].iloc[0])} kararı, {row['model_status']}"
            ui.items([(f"İlk 5 sıra: {codes}", note)], "")


def _all(f: Frame) -> None:
    """In the fixed order of the strategies, not by profit."""
    cells = []
    for row in f.portfolios:
        curve = queries.equity(f.db, row["id"])
        if not len(curve):
            continue
        total = curve["value"].iloc[-1] / row["capital"] - 1
        cells.append(
            (
                row["title"],
                ui.signed(total),
                f"{number(curve['value'].iloc[-1], 0)} {f.ws.currency}",
                ui.direction(total),
            )
        )
    ui.strip(cells)
    st.caption("Portföyler birbirinden bağımsızdır; değerleri toplanmaz. Sıra sabittir, başarı sırası değildir.")


def _health(f: Frame) -> None:
    if f.ws.demo:
        ui.items([("Demo bir kez oynatıldı; zamanlanmış iş yoktur.", "")], "")
        return
    jobs = queries.jobs(f.db, f.ws.market, limit=4)
    from qlib_bist.paper_trading.scheduler import JOB_TITLES

    rows = [(f"{JOB_TITLES[j.job]}: {j.status}. {j.detail}", queries.day(j.session)) for j in jobs.itertuples()]
    ui.items(rows, "Henüz çalışmış bir iş yok.")
