"""Sanal Portföy."""

import streamlit as st

from qlib_bist.paper_trading.reports import COST_NOTE, STATUS_TITLES, number

from .. import charts, queries, ui
from ..frame import Frame, unavailable
from .overview import _reference

_KINDS = {"ALIM": "alım", "SATIM": "satım", "NAKIT_HAK": "temettü veya hak", "BOLUNME": "bölünme"}


def show(f: Frame) -> None:
    ws = f.ws
    row = f.choose("portfolio")
    if row is None:
        unavailable(f) if f.context is None else ui.empty("Henüz sanal portföy yok", "İlk döngü altı portföyü açar.")
        return
    curve = queries.equity(f.db, row["id"])
    if not len(curve):
        ui.empty("Portföy henüz değerlenmedi", "İlk değer, bir sonraki döngüden sonra görünür.")
        return
    found = next((p for p in f.report["portfolios"] if p["id"] == row["id"]), None)
    assert found is not None
    if found["halt"]:
        ui.html('<div class="q-halt"><b>Bu portföy durduruldu.</b> {reason}</div>', reason=found["halt"])
    costs = found["commission"] + found["slippage"]
    ui.strip(
        [
            ("Değer", f"{number(found['value'])} {ws.currency}", queries.day(found["session"]), ""),
            ("Kullanılabilir nakit", number(found["settled_cash"]), ws.currency, ""),
            ("Takas bekleyen", number(found["unsettled_cash"]), "satıştan gelecek nakit", ""),
            (
                "Toplam sanal K/Z",
                ui.signed(found["total_return"]),
                ui.signed_amount(found["total_profit"], ws.currency),
                ui.direction(found["total_return"]),
            ),
            ("Toplam maliyet", number(costs), "komisyon ve kayma", ""),
            ("Açık pozisyon", str(len(found["positions"])), f"sürüm {row['version']}", ""),
        ]
    )
    left, right = st.columns([5, 3], gap="medium")
    title, mark = _reference(f, row, curve)
    with left:
        st.header("Değer gelişimi")
        figure = charts.equity_chart(
            {row["name"]: (row["title"], curve["value"])}, mark=None if mark is None else (title or "", mark)
        )
        st.plotly_chart(figure, theme=None, config=charts.CONFIG, key="portfolio-equity")
    with right:
        st.header("Zirveden düşüş")
        limit = row["config"]["risk"]["max_drawdown"]
        st.plotly_chart(
            charts.drawdown_chart(curve["drawdown"], limit), theme=None, config=charts.CONFIG, key="portfolio-drawdown"
        )
        if title not in (None, "Endeks"):
            st.caption("Veride endeks yok; karşılaştırma al ve tut portföyüyle yapılır.")
    orders = queries.orders(f.db, row["id"])
    names = ["Pozisyonlar", "Dağılım", "Bekleyen emirler", "Emir geçmişi", "Reddedilenler", "İşlemler", "Takas"]
    positions, allocation, waiting, history, rejected, trades, settlement = st.tabs(names)
    with positions:
        table = queries.pd.DataFrame(found["positions"])
        if len(table):
            table["profit"] = table["price"] / table["average_cost"] - 1
        ui.table(
            table,
            {
                "instrument": ("Hisse", None),
                "shares": ("Adet", ui.WHOLE),
                "average_cost": ("Ortalama maliyet", ui.AMOUNT),
                "price": ("Son fiyat", ui.AMOUNT),
                "value": (f"Değer ({ws.currency})", ui.AMOUNT),
                "weight": ("Ağırlık", ui.SHARE),
                "profit": ("Sanal K/Z", ui.CHANGE),
            },
            key="positions",
            nothing="Açık pozisyon yok.",
        )
    with allocation:
        parts = {q["instrument"]: q["weight"] for q in found["positions"] if q["weight"]}
        parts["Nakit"] = (found["settled_cash"] + found["unsettled_cash"]) / found["value"]
        st.plotly_chart(charts.share_bars(parts), theme=None, config=charts.CONFIG, key="allocation")
    order_columns = {
        "decision_session": ("Karar", ui.DAY),
        "target_session": ("Seans", ui.DAY),
        "instrument": ("Hisse", None),
        "requested": ("İstenen", ui.WHOLE),
        "approved": ("Onaylanan", ui.WHOLE),
        "state": ("Durum", None),
        "explanation": ("Açıklama", None),
        "result": ("Sonuç", None),
    }
    if len(orders):
        orders["state"] = orders["status"].map(STATUS_TITLES)
    with waiting:
        table = orders[orders["status"] == "BEKLIYOR"] if len(orders) else orders
        ui.table(table, order_columns, key="waiting", nothing="Bekleyen sanal emir yok.")
        st.caption("Emirler bir sonraki seansın açılış fiyatıyla, yalnızca sanal olarak gerçekleşir.")
    with history:
        table = orders[orders["outcome"] != "REJECTED"] if len(orders) else orders
        ui.table(table, order_columns, key="orders", nothing="Emir yok.")
    with rejected:
        table = orders[orders["outcome"] == "REJECTED"] if len(orders) else orders
        ui.table(table, order_columns, key="rejected", nothing="Reddedilen emir yok.")
    with trades:
        table = queries.transactions(f.db, row["id"])
        if len(table):
            table["kind"] = table["kind"].map(lambda kind: _KINDS.get(kind, kind))
        ui.table(
            table,
            {
                "session": ("Seans", ui.DAY),
                "kind": ("İşlem", None),
                "instrument": ("Hisse", None),
                "shares": ("Adet", ui.WHOLE),
                "price": ("Fiyat", ui.AMOUNT),
                "amount": (f"Nakit ({ws.currency})", ui.AMOUNT),
                "commission": ("Komisyon", ui.AMOUNT),
                "slippage": ("Kayma", ui.AMOUNT),
                "note": ("Not", None),
            },
            key="trades",
            nothing="Sanal işlem yok.",
        )
        st.caption(COST_NOTE)
    with settlement:
        ui.table(
            queries.pending_cash(f.db, row["id"]),
            {"due_session": ("Hesaba geçeceği seans", ui.DAY), "amount": (f"Tutar ({ws.currency})", ui.AMOUNT)},
            key="settlement",
            nothing="Takas bekleyen nakit yok.",
        )
