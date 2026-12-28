"""Strateji Karşılaştırma. Past simulations and paper trading are never put into one table."""

from typing import Any, Dict

import pandas as pd
import streamlit as st

from qlib_bist.models.governance import Requirements
from qlib_bist.paper_trading.monitoring import MIN_SESSIONS

from .. import charts, queries, ui
from ..frame import Frame, no_portfolios

_COLUMNS = {
    "title": ("Strateji", None),
    "sessions": ("Seans", ui.WHOLE),
    "net_return": ("Net getiri", ui.CHANGE),
    "annual_return": ("Yıllık getiri", ui.CHANGE),
    "max_drawdown": ("En büyük düşüş", ui.CHANGE),
    "sharpe": ("Sharpe", ui.AMOUNT),
    "sortino": ("Sortino", ui.AMOUNT),
    "annual_turnover": ("Yıllık devir (kat)", ui.AMOUNT),
    "costs": ("Toplam maliyet", ui.AMOUNT),
    "average_invested": ("Ort. yatırım oranı", ui.SHARE),
    "excess_low": ("Fark, alt sınır", ui.CHANGE),
    "excess_high": ("Fark, üst sınır", ui.CHANGE),
}


def show(f: Frame) -> None:
    paper, past = st.tabs(["Demo oynatımı" if f.ws.demo else "İleriye dönük sanal işlem", "Geçmiş simülasyonlar"])
    with paper:
        _paper(f)
    with past:
        _past(f)


def _paper(f: Frame) -> None:
    if not f.portfolios:
        no_portfolios(f, "compare")
        return
    if f.ws.demo:
        st.caption("Uydurma fiyatların baştan oynatılmasıdır; ileriye dönük bir kanıt değildir.")
    curves = {row["name"]: (row["title"], queries.equity(f.db, row["id"])["value"]) for row in f.portfolios}
    curves = {name: pair for name, pair in curves.items() if len(pair[1]) > 1}
    if curves:
        st.plotly_chart(charts.equity_chart(curves, height=380), theme=None, config=charts.CONFIG, key="compare-equity")
    table, title = f.remember("comparison", lambda: queries.comparison(f.db, f.ws.market))
    needed = Requirements().forward_sessions
    sessions = max((p["prospective"]["sessions"] for p in f.report["portfolios"]), default=0)
    if sessions < needed:
        ui.empty(
            f"Sonuç çıkarmak için erken: {sessions} / {needed} ileriye dönük seans",
            "Kısa dönemde yıllık getiri, Sharpe ve Sortino büyük ölçüde şanstan etkilenir. "
            f"{MIN_SESSIONS} seanstan azsa hiç hesaplanmaz.",
        )
    ui.table(table, _COLUMNS, key="compare-paper")
    _intervals(table, title)
    st.caption(
        "Tüm rakamlar komisyon ve kayma sonrasıdır. Sıra sabittir; tablo en iyi stratejiyi seçmek için değildir. "
        "Risksiz faiz sıfır kabul edilmiştir."
    )
    if f.context is not None:
        ui.items([(label, "") for label in f.context.labels], "")


def _intervals(table: pd.DataFrame, title: Any) -> None:
    if title is None or "excess_low" not in table:
        return
    known = table.dropna(subset=["excess_low"])
    if not len(known):
        return
    st.header(f"Yıllık fark ve belirsizliği ({title} ile karşılaştırma)")
    rows = [(r.title, r.annual_excess, r.excess_low, r.excess_high) for r in known.itertuples()]
    st.plotly_chart(charts.interval_chart(rows), theme=None, config=charts.CONFIG, key=f"interval-{title}-{len(rows)}")
    st.caption("Çizgiler %95 güven aralığıdır. Aralık sıfırı içeriyorsa fark, şanstan ayırt edilemiyor demektir.")


def _past(f: Frame) -> None:
    tests = queries.evaluations(f.ws.base, f.ws.currency) if not f.ws.demo else []
    if not tests:
        ui.empty(
            "Bu pazar için geçmiş simülasyon yok",
            "ABD araştırmasının sonuçları yalnızca ABD modunda görünür; BIST için kanıt sayılmaz.",
        )
        return
    for test in tests:
        years = test["test_years"]
        st.header(ui.plain(f"{test['data']}, {min(years)} ile {max(years)} arası"))
        limits = ["Sonuçları daha önce görülmüş dönem; yalnızca keşif amaçlıdır.", test["label"]]
        limits += [] if test["dividends_included"] else ["Temettüler dahil değildir."]
        ui.items([(text, "") for text in limits], "")
        for kind, rows in test["strategies"].items():
            st.subheader(
                {"whole shares": "Tam adet hisse", "fractional shares": "Kesirli hisse (varsayımsal)"}.get(kind, kind)
            )
            table = pd.DataFrame(rows).rename(columns={"name": "title"})
            ui.table(table, _COLUMNS, key=f"past-{test['data']}-{kind}")
        _past_intervals(test)


def _past_intervals(test: Dict[str, Any]) -> None:
    table = pd.DataFrame(test["strategies"].get("whole shares", [])).rename(columns={"name": "title"})
    if "annual_excess" in table:
        _intervals(table, "karşılaştırma varlığı")
