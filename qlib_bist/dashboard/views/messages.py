"""Bildirimler. The token is never read into the page, only whether it exists."""

from datetime import timedelta

import streamlit as st

from qlib_bist.news.items import local_time
from qlib_bist.notifications.collect import pending
from qlib_bist.notifications.outbox import KINDS, MAX_PER_DAY, history
from qlib_bist.notifications.telegram import read_chats, read_credentials, telegram_settings
from qlib_bist.paper_trading.settings import read_extra

from .. import actions, ui
from ..frame import Frame

_MODES = {
    "KAPALI": ("Kapalı", "hiçbir mesaj hazırlanmaz"),
    "DENEME": ("Deneme", "mesaj hazırlanır, gönderilmez"),
    "ACIK": ("Açık", "izinli sohbetlere gönderilir"),
}
_STATES = {
    "BEKLIYOR": "bekliyor",
    "TAMAM": "gönderildi",
    "DENEME": "deneme, gönderilmedi",
    "BASARISIZ": "gönderilemedi",
    "SURESI_GECTI": "süresi geçti",
}


def show(f: Frame) -> None:
    ws = f.ws
    settings = telegram_settings(read_extra(ws.folder, "telegram"))
    ready, token, chats = False, "yok", 0
    if not ws.demo:
        try:
            chats = len(read_credentials(ws.env_file).chats)
            ready, token = chats > 0, "var, gizli"
        except ValueError:
            try:
                chats = len(read_chats(ws.env_file))
            except ValueError:
                pass
    title, note = _MODES[settings.mode]
    ui.strip(
        [
            ("Telegram", title, note, "small"),
            ("Bot anahtarı", token, "yalnızca .env dosyasında", "small"),
            ("İzinli sohbet", str(chats), "numaralar gösterilmez", "small"),
            ("Mesaj türü", f"{len(settings.kinds)} / {len(KINDS)}", f"günde en çok {MAX_PER_DAY} mesaj", "small"),
        ]
    )
    st.caption(
        "Telegram kapalı gelir ve tek yönlüdür; oradan komut alınmaz. Açmak için docs/paper-trading/telegram.md "
        "dosyasındaki adımları izleyin. Bu panel ayarı kendiliğinden değiştirmez."
    )
    preview, sent = st.tabs(["Önizleme", "Geçmiş"])
    with preview:
        messages = pending(f.db, f.moment, f.moment - timedelta(days=1), settings)
        st.caption(f"Son 24 saat için {len(messages)} mesaj. Önizleme hiçbir şey göndermez.")
        for _, _, text in messages:
            with st.container(border=True):
                st.text(text)
        if not messages:
            ui.empty("Hazırlanacak mesaj yok", "Son 24 saatte bildirilecek bir olay kaydedilmedi.")
    with sent:
        rows = history(f.db, 50)
        for row in rows:
            state = _STATES[row["status"]]
            with st.expander(ui.plain(f"{local_time(row['created_at'])}: {KINDS[row['kind']][0]} ({state})")):
                st.text(row["text"])
        if not rows:
            ui.empty("Gönderim geçmişi yok", "Bildirimler açılınca hazırlanan mesajlar burada listelenir.")
    st.header("Deneme mesajı")
    if ws.demo:
        st.caption("Demo modunda mesaj gönderilemez.")
    elif not ready:
        st.caption("Önce .env dosyasına bot anahtarını ve sohbet numaranızı ekleyin.")
    if st.button("Deneme mesajı gönder", disabled=not ready, icon=":material/send:"):
        text = f"Telegram üzerinden {chats} izinli sohbete tek bir deneme mesajı gönderilecek."
        ui.ask(ws, "Deneme mesajı", text, "Gönder", lambda phrase: actions.send_test(ws, phrase), phrase=True)
