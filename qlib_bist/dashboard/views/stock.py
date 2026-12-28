"""Hisse Analizi."""

from typing import Any, Dict, List

import streamlit as st

from qlib_bist.intelligence.report import analyse_stock
from qlib_bist.news.kap import MKK_TERMS
from qlib_bist.news.store import known_news
from qlib_bist.paper_trading.reports import number, percent
from qlib_bist.paper_trading.settings import load_settings

from .. import charts, indicators, queries, ui
from ..frame import Frame, unavailable
from .news import cards

_TITLES = {
    "return_1": "1 seans",
    "return_5": "5 seans",
    "return_20": "20 seans",
    "return_60": "60 seans",
    "return_250": "250 seans",
    "distance_to_average_200": "200 gün ortalamasına uzaklık",
    "distance_to_high_250": "250 gün zirvesine uzaklık",
    "yearly_volatility_20": "Yıllık oynaklık (20 gün)",
}
_FIGURES = {
    "revenue": "Satış geliri",
    "revenue_growth": "Satış büyümesi",
    "net_income": "Net kâr",
    "earnings_growth": "Kâr büyümesi",
    "net_margin": "Net kâr marjı",
    "return_on_equity": "Özkaynak kârlılığı",
    "debt_to_equity": "Borç / özkaynak",
}
_CLASSES = {
    "BUY": "BUY (üst sıra)",
    "HOLD": "HOLD (orta sıra)",
    "SELL": "SELL (alt sıra)",
    "NO_SIGNAL": "NO_SIGNAL (sinyal yok)",
    "INSUFFICIENT_DATA": "INSUFFICIENT_DATA (veri yetersiz)",
}
_RANGES = {"3 ay": 63, "6 ay": 126, "1 yıl": 252, "Tümü": 700}


def show(f: Frame) -> None:
    ws, context = f.ws, f.context
    if context is None:
        unavailable(f)
        symbol = st.text_input("Hisse kodu", max_chars=10, placeholder="Örneğin THYAO").strip().upper()
        if not symbol:
            st.caption("Fiyat olmadan da kayıtlı haberleri görmek için bir kod yazın.")
            return
        if not symbol.isalnum():
            st.error("Hisse kodu yalnızca harf ve rakamlardan oluşur.")
            return
    else:
        codes = sorted(context.shares)
        kept = st.session_state.get("symbol")
        place, spans, overlays, panels = st.columns([2, 3, 3, 2], vertical_alignment="bottom")
        symbol = place.selectbox(
            "Hisse", codes, index=codes.index(kept) if kept in codes else 0, key=f"stock-{ws.mode.key}"
        )
        st.session_state["symbol"] = symbol
        span = spans.segmented_control("Dönem", list(_RANGES), default="6 ay") or "6 ay"
        averages = overlays.pills("Ortalamalar", indicators.AVERAGES, selection_mode="multi", default=[20, 50])
        lower = panels.pills("Göstergeler", ["RSI", "MACD"], selection_mode="multi", default=["RSI", "MACD"])
        if context.history.close[symbol].notna().any():
            table = f.remember(f"candles-{symbol}", lambda: indicators.candles(context, symbol))
            figure = charts.price_chart(
                table.iloc[-_RANGES[span] :], sorted(averages), rsi="RSI" in lower, macd="MACD" in lower
            )
            st.plotly_chart(figure, theme=None, config=charts.CONFIG, key="stock-price")
            st.caption("Bölünme ve bedelsize göre düzeltilmiş gün sonu fiyatları; temettü düzeltmesi yoktur.")
        else:
            ui.empty("Bu hissenin fiyatı yok", "Veri setinde kayıtlı fiyat bulunmuyor.")

    def compute() -> Dict[str, Any]:
        return analyse_stock(
            f.db, ws.clock, context, symbol, f.moment,
            settings=load_settings(ws.folder)[ws.market], folder=ws.folder, registry=ws.registry,
        ).to_dict()  # fmt: skip

    report = f.remember(f"stock-{symbol}", compute)
    ui.html(
        '<div class="q-empty"><b>Araştırma sınıfı: {kind}</b>{reason}. {note}</div>',
        kind=_CLASSES[report["classification"]],
        reason=report["reason"].rstrip("."),
        note=report["disclaimer"],
    )
    names = ["Teknik", "Temel", "Yapay zekâ", "Haberler", "KAP", "Riskler", "Eksikler ve kaynak"]
    technical, fundamental, models, news, kap, risks, missing = st.tabs(names)
    with technical:
        _figures(report["technical"], _TITLES, set())
    with fundamental:
        _figures(report["fundamental"], _FIGURES, {"revenue", "net_income", "debt_to_equity"})
        st.caption("Yalnızca o gün açıklanmış bilançolar kullanılır. Haber ve bilanço, sınıfı değiştirmez.")
    with models:
        _models(report["models"])
    entries = known_news(f.db, ws.market, f.moment, instrument=symbol, days=365, limit=60)
    with news:
        cards([row for row in entries if row["kind"] == "HABER"], "Bu şirketle eşleşen haber yok.")
    with kap:
        if ws.market != "BIST":
            ui.empty("KAP yalnızca BIST şirketleri içindir", "ABD hisseleri için KAP bildirimi yoktur.")
        else:
            if not ws.demo:
                ui.empty("KAP bağlantısı yok", f"MKK API koşulları doğrulanmadı ({MKK_TERMS.terms_url}).")
            cards([row for row in entries if row["kind"] == "KAP"], "Kayıtlı KAP bildirimi yok.")
    with risks:
        ui.items(
            [(text, "") for text in report["risks"]], "Kayıtlı bir risk notu yok. Bu, risk olmadığı anlamına gelmez."
        )
        for held in report["portfolio"]:
            st.markdown(ui.plain(held["strategy"]))
            ui.meters(
                [
                    ("Hisse ağırlığı", held["weight"], held["weight_limit"]),
                    ("Sektör ağırlığı", held["sector_weight"], held["sector_limit"]),
                ]
            )
    with missing:
        st.subheader("Eksik bilgiler")
        ui.items([(text, "") for text in report["missing"]], "Bilinen bir eksik yok.")
        st.subheader("Veri kalitesi")
        ui.items([(text, "") for text in report["data_quality"]], "Bilinen bir sorun yok.")
        if context is not None:
            st.subheader("Fiyatların kaynağı")
            ui.table(
                queries.provenance(context, symbol),
                {
                    "provider": ("Sağlayıcı", None),
                    "source": ("Kaynak", None),
                    "min": ("İlk gün", ui.DAY),
                    "max": ("Son gün", ui.DAY),
                    "size": ("Satır", ui.WHOLE),
                    "retrieved_at": ("Alınma", ui.DAY),
                },
                key="provenance",
            )


def _figures(values: Dict[str, float], titles: Dict[str, str], plain: set) -> None:
    cells = []
    if "close" in values:
        cells.append(("Son kapanış", number(values["close"]), "", ""))
    for name, title in titles.items():
        if name in values:
            change = name.startswith(("return_", "distance_")) and name != "return_on_equity"
            change = change or name.endswith("growth")
            text = (
                number(values[name]) if name in plain else ui.signed(values[name]) if change else percent(values[name])
            )
            cells.append((title, text, "", ui.direction(values[name]) if change else ""))
    if cells:
        ui.strip(cells)
    else:
        ui.empty("Veri yok", "Bu bölüm için izinli ve güncel bilgi bulunmuyor.")


def _models(models: List[Dict[str, Any]]) -> None:
    if not models:
        ui.empty("Model sonucu yok", "Bu hisse için çalışan bir model yok veya veri yeterli değil.")
    for model in models:
        st.subheader(ui.plain(model["strategy"]))
        ui.strip(
            [
                ("Sınıf", model["classification"], "", "small"),
                ("Sıra", f"{model['rank']} / {model['universe_size']}", "", "small"),
                (
                    "Model tahmini",
                    ui.signed(model["predicted_return"]),
                    "20 seans, ortalama hisseye göre fark",
                    "small",
                ),
                ("Durum", model["model_status"], model["model_version"], "warn small"),
            ]
        )
        ui.items([(model["explanation"], "En etkili girdiler"), (model["evidence"], "Kanıt")], "")
