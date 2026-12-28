"""Piyasa Tarayıcı."""

import streamlit as st

from .. import queries, ui
from ..frame import Frame, unavailable

_ALL = "Tümü"


def show(f: Frame) -> None:
    context = f.context
    if context is None:
        unavailable(f)
        return
    table = f.remember("scanner", lambda: queries.scanner(f.db, context)).reset_index()
    ranks = {name: queries.BY_NAME[name[5:]].title for name in table if name.startswith("rank_")}
    search, sector, signal, quality = st.columns([2, 2, 2, 2])
    text = search.text_input("Hisse ara", placeholder="Kod veya ad", max_chars=40).strip().casefold()
    sectors = sorted(table["sector"].dropna().unique())
    chosen = sector.multiselect("Sektör", sectors, placeholder="Tüm sektörler")
    options = [_ALL, *(f"{title} seçti" for title in ranks.values()), "Hiçbir model seçmedi"] if ranks else [_ALL]
    wanted = signal.selectbox("Araştırma sinyali", options)
    state = quality.selectbox("Veri kalitesi", [_ALL, *sorted(table["quality"].unique())])
    if text:
        names = table["instrument"].str.casefold() + " " + table["name"].fillna("").str.casefold()
        table = table[names.str.contains(text, regex=False)]
    if chosen:
        table = table[table["sector"].isin(chosen)]
    flags = [name for name in table if name.startswith("chosen_")]
    if wanted == "Hiçbir model seçmedi":
        table = table[~table[flags].any(axis=1)]
    elif wanted != _ALL:
        name = next(name for name, title in ranks.items() if wanted == f"{title} seçti")
        table = table[table[name.replace("rank_", "chosen_")]]
    if state != _ALL:
        table = table[table["quality"] == state]
    up, down = int((table["change"] > 0).sum()), int((table["change"] < 0).sum())
    entry = queries.freshness(f.db, f.ws.market) or {}
    st.caption(
        f"{len(table)} hisse, {up} yükselen, {down} düşen. Fiyatlar {queries.day(context.last_session)} kapanışı, "
        f"veri kaydı {queries.day(entry.get('registered_at'))}."
    )
    columns = {
        "instrument": ("Hisse", None),
        "name": ("Şirket", None),
        "sector": ("Sektör", None),
        "close": (f"Son fiyat ({f.ws.currency})", ui.AMOUNT),
        "change": ("Günlük", ui.CHANGE),
        "volume": ("Hacim (adet)", ui.WHOLE),
        "return_20": ("20 seans", ui.CHANGE),
        "return_60": ("60 seans", ui.CHANGE),
        "rsi": ("RSI 14", ui.ONE),
        "trend": ("200 gün ort. farkı", ui.CHANGE),
        **{name: (f"Sıra: {title.split(' (')[0]}", ui.WHOLE) for name, title in ranks.items()},
        "quality": ("Veri", None),
    }
    ui.table(table, columns, key="scanner", height=620, nothing="Bu ölçütlere uyan hisse yok.")
    st.caption(
        "Sütun başlığına tıklayarak sıralayın. Getiriler bölünmeye göre düzeltilmiştir, temettü içermez. "
        + ("Model sıraları son karar gününe aittir; modeller UNVALIDATED durumundadır." if ranks else "")
    )
