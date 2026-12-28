"""Haberler ve KAP. News are untrusted text: shown escaped, never as Markdown."""

from datetime import date, timedelta
from typing import Any, Dict, List

import streamlit as st

from qlib_bist.news.classify import EVENTS, RULES, SENTIMENTS
from qlib_bist.news.items import local_time
from qlib_bist.news.kap import MKK_TERMS
from qlib_bist.news.service import news_settings, source_states
from qlib_bist.news.store import known_news
from qlib_bist.paper_trading.settings import read_extra

from .. import actions, ui
from ..frame import Frame
from ..jobs import JOBS

_ALL = "Tümü"
_MATCH = {"KAYNAK": "kaynağın verdiği kod", "BASLIK": "başlıkta geçiyor", "METIN": "metinde geçiyor"}


def cards(rows: List[Dict[str, Any]], nothing: str) -> None:
    """Show news items with their source, both times and the words that decided the class."""
    if not rows:
        ui.empty("Kayıt yok", nothing)
        return
    parts = []
    for row in rows:
        tags = [EVENTS[row["event"]], SENTIMENTS[row["sentiment"]], *row["instruments"][:8]]
        labels = "".join(f'<span class="q-tag">{ui.escape(tag)}</span>' for tag in tags)
        if row["is_synthetic"]:
            labels = f'<span class="q-tag synthetic">SENTETİK</span>{labels}'
        words = ", ".join(_evidence(row["label_evidence"])) or "belirleyici kelime bulunmadı"
        source = ui.link(row["url"], "Kaynağı aç") or "Bağlantı yok"
        body = f"<p>{ui.escape(row['body'][:400])}</p>" if row["body"] else ""
        parts.append(
            f'<div class="q-news"><h4>{ui.escape(row["title"])}</h4>{labels}{body}'
            f"<small>{ui.escape(row['source'])}. Yayın: {ui.escape(local_time(row['published_at']))}. "
            f"Bota ulaşma: {ui.escape(local_time(row['available_at']))}. {source}.<br>"
            f"Sınıflandırma nedeni: {ui.escape(words)}</small></div>"
        )
    st.html("".join(parts))


def _evidence(found: Any) -> List[str]:
    if isinstance(found, dict):
        return [word for part in found.values() for word in _evidence(part)]
    if isinstance(found, (list, tuple)):
        return [word for part in found for word in _evidence(part)]
    return [str(found)]


def show(f: Frame) -> None:
    ws = f.ws
    if ws.demo:
        ui.empty("KAP bağlantısı yok", "Aşağıdaki bildirimler sentetiktir; gerçek KAP kaydı değildir.")
    elif ws.market == "BIST":
        ui.empty(
            "KAP: DATA_UNAVAILABLE",
            f"MKK API Portal koşulları doğrulanmadığı için bağlantı kapalı ({MKK_TERMS.terms_url}). "
            "KAP sitesi otomatik olarak okunmaz.",
        )
    last = f.moment.date()
    period, company, event, sentiment = st.columns([2, 2, 2, 2])
    chosen = period.date_input(
        "Yayın tarihi", (last - timedelta(days=90), last), max_value=max(last, date.today()), format="DD.MM.YYYY",
        key=f"news-dates-{ws.mode.key}",
    )  # fmt: skip
    first, until = chosen if isinstance(chosen, tuple) and len(chosen) == 2 else (last - timedelta(days=90), last)
    rows = known_news(f.db, ws.market, f.moment, days=max(1, (last - first).days + 1), limit=2000)
    codes = sorted({code for row in rows for code in row["instruments"]})
    code = company.selectbox("Şirket", [_ALL, *codes], key=f"news-company-{ws.mode.key}")
    kinds = event.multiselect("Olay", list(EVENTS), format_func=EVENTS.__getitem__, placeholder="Tüm olaylar")
    moods = sentiment.multiselect("Duygu", list(SENTIMENTS), format_func=SENTIMENTS.__getitem__, placeholder="Tümü")
    rows = [
        row
        for row in rows
        if str(first) <= row["published_at"][:10] <= str(until)
        and (code == _ALL or code in row["instruments"])
        and (not kinds or set(kinds) & {row["event"], *row["events"]})
        and (not moods or row["sentiment"] in moods)
    ]
    counts = {name: sum(row["sentiment"] == name for row in rows) for name in SENTIMENTS}
    ui.strip(
        [
            ("Haber ve bildirim", str(len(rows)), "", ""),
            *((title[:1].upper() + title[1:], str(counts[name]), "", "") for name, title in SENTIMENTS.items()),
        ]
    )
    st.caption(
        f"Sınıflar kural tabanlıdır ({RULES}) ve yanılabilir. 55 uydurma test cümlesinde olay %87, duygu %69 doğruydu; "
        "gerçek haberlerdeki başarı ölçülmedi. Haberler portföy kararlarını değiştirmez."
    )
    pages = max(1, -(-len(rows) // 20))
    page = st.number_input("Sayfa", 1, pages, 1, width=160) if pages > 1 else 1
    cards(rows[20 * (int(page) - 1) : 20 * int(page)], "Bu ölçütlere uyan haber bulunmuyor.")
    if not ws.demo:
        _sources(f)


def _sources(f: Frame) -> None:
    ws = f.ws
    st.header("Kaynaklar")
    settings = news_settings(read_extra(ws.folder, "haber"))
    names = [*(["TCMB"] if settings.tcmb else []), *(terms.provider for terms, _ in settings.feeds)]
    if not names:
        ui.empty("Haber toplama kapalı", "Açmak için docs/paper-trading/haberler.md dosyasındaki adımları izleyin.")
    rows = [
        (f"{state['source']}: {state['status']}. {state['detail']}", f"Son deneme {local_time(state['checked_at'])}")
        for state in source_states(f.db)
    ]
    if rows:
        ui.items(rows, "")
    if names and st.button("Kaynakları şimdi oku", disabled=JOBS.busy, icon=":material/sync:"):
        ui.background(ws, "Haber güncelleme", lambda show: actions.refresh_news(ws, show))
    with st.expander("Kendi haber dosyamı içe aktar"):
        with st.form("news-file", border=False, clear_on_submit=True):
            file = st.file_uploader("CSV veya JSONL dosyası (en çok 20 MB)", type=["csv", "jsonl"])
            source = st.text_input("Kaynak adı", max_chars=80)
            permission = st.text_input("Kullanmanıza izin veren koşul veya belge", max_chars=400)
            if st.form_submit_button("İçe aktar") and file is not None:
                try:
                    ui.flash(actions.import_news(ws, file.name, file.getvalue(), source, permission))
                except Exception as problem:
                    ui.flash(ui.explain(problem), "error")
                st.rerun()
