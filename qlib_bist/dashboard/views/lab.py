"""Yapay Zekâ Laboratuvarı."""

import re
from typing import Any, Dict, List

import pandas as pd
import streamlit as st

from qlib_bist.config.paths import REPOSITORY_ROOT
from qlib_bist.models.governance import Requirements
from qlib_bist.paper_trading.reports import jobs_text, number, outlook, percent
from qlib_bist.paper_trading.strategies import HORIZON

from .. import actions, queries, ui
from ..frame import Frame, no_portfolios

COLAB = "https://colab.research.google.com/"
_FAMILIES = {"random_forest": "Rastgele Orman", "ridge": "Ridge regresyonu", "linear": "Doğrusal regresyon"}


def show(f: Frame) -> None:
    st.warning(
        "Bütün modeller UNVALIDATED durumundadır. Hiçbiri kendiliğinden doğrulanmış sayılmaz; sonuçları araştırma içindir.",
        icon=":material/science:",
    )
    models, progress, colab = st.tabs(["Modeller", "126 seanslık izleme", "Google Colab"])
    with models:
        _models(f)
    with progress:
        _progress(f)
    with colab:
        _colab(f)


def _models(f: Frame) -> None:
    rows: List[Dict[str, Any]] = []
    for row in f.portfolios:
        if row["model_version"]:
            path = f.ws.folder / "modeller" / f"{row['model_version']}.json"
            about = f.remember(f"model-{row['model_version']}", lambda path=path: queries.model_file(path))
            status = f.ws.registry.status(row["model_version"]).value
            rows.append({"use": row["title"], "model_version": row["model_version"], "status": status, **about})
    if not f.ws.demo:
        rows += [{"use": "Colab'dan alındı", **entry} for entry in queries.imported_models(f.ws.base)]
    table = pd.DataFrame(rows)
    if len(table):
        table["family"] = table["family"].map(lambda name: _FAMILIES.get(name, name))
        table["settings"] = table["settings"].map(lambda v: ", ".join(f"{k}={x}" for k, x in (v or {}).items()))
        table["origin"] = table["is_synthetic"].map(lambda v: "sentetik" if v else "gerçek")
    ui.table(
        table,
        {
            "use": ("Kullanım", None),
            "family": ("Model", None),
            "model_version": ("Sürüm", None),
            "status": ("Durum", None),
            "market": ("Pazar", None),
            "horizon": ("Ufuk (seans)", ui.WHOLE),
            "trained_until": ("Eğitim sonu", ui.DAY),
            "inputs": ("Girdi sayısı", ui.WHOLE),
            "settings": ("Ayarlar", None),
            "origin": ("Eğitim verisi", None),
        },
        key="models",
        nothing="Bu modda kayıtlı model yok. Modeller, veri geldikten sonra ilk döngüde eğitilir.",
    )
    if not f.ws.demo:
        _trial(f)
    st.header("Ölçülen kalite")
    tests = [] if f.ws.demo else queries.evaluations(f.ws.base, f.ws.currency)
    if not tests:
        ui.empty("Ölçüm yok", "Gerçek ve yeterli geçmiş veri olmadan bir modelin tahmin gücü ölçülemez.")
    for test in tests:
        st.caption(ui.plain(f"{test['data']}: {test['label']}"))
        ui.table(
            pd.DataFrame(test["information"]),
            {
                "name": ("Model ve ufuk", None),
                "rank_ic": ("Sıra korelasyonu", _three),
                "rank_ic_t": ("t değeri", ui.AMOUNT),
                "ic": ("Korelasyon", _three),
                "days": ("Gün", ui.WHOLE),
            },
            key=f"information-{test['data']}",
        )
    if tests:
        st.caption("Bu dönem daha önce görüldü; rakamlar keşif amaçlıdır ve bir modeli doğrulamaz.")


def _trial(f: Frame) -> None:
    """Let the user see that an imported model works on this computer."""
    versions = [entry["model_version"] for entry in queries.imported_models(f.ws.base)]
    if not versions:
        return
    st.header("Colab modelini yerelde dene")
    st.caption(
        "Model, bu bilgisayarda üretilen uydurma fiyatlarla çalıştırılır. Yalnızca dosyanın burada çalıştığını gösterir; "
        "sıralamanın hiçbir anlamı yoktur, kaydedilmez ve portföylere ulaşmaz."
    )
    version = st.selectbox("Model", versions)
    if st.button("Sentetik veriyle dene", icon=":material/experiment:"):
        try:
            with st.spinner("Uydurma fiyatlar hazırlanıyor ve model çalışıyor"):
                st.session_state["trial"] = actions.trial(f.ws, version)
        except Exception as problem:
            st.session_state.pop("trial", None)
            ui.error(f.ws, problem)
    trial = st.session_state.get("trial")
    if trial is None or trial.description["model_version"] != version:
        return
    st.warning(
        "SENTETİK DENEME. Aşağıdaki şirketler ve sayılar uydurmadır; gerçek BIST tahmini değildir.",
        icon=":material/science:",
    )
    st.text(
        f"Model yüklendi ve çalıştı: {trial.inputs} girdi, {len(trial.signals)} uydurma hisse, "
        f"{queries.day(trial.session)} seansı. Durum: {trial.description['status']}"
    )
    rows = [{"rank": s.rank, "symbol": s.symbol, "value": s.predicted_return} for s in trial.signals]
    ui.table(
        pd.DataFrame(rows),
        {"rank": ("Sıra", ui.WHOLE), "symbol": ("Uydurma hisse", None), "value": ("Model çıktısı", _four)},
        key="trial",
        height=240,
    )


def _four(value: Any) -> str:
    return number(value, 4)


def _three(value: Any) -> str:
    return "–" if pd.isna(value) else number(value, 3)


def _progress(f: Frame) -> None:
    needed = Requirements().forward_sessions
    if f.ws.demo:
        st.caption("Demodaki seanslar uydurmadır ve gerçek izlemeye sayılmaz.")
    if not f.report["portfolios"]:
        ui.empty(
            f"İzleme başlamadı: 0 / {needed} seans",
            "Sayaç, gerçek ve yeterli veri geldikten sonra sizin yazılı onayınızla başlar.",
        )
        if f.context is not None:
            no_portfolios(f, "lab")
    if f.report["reliability"] and f.report["reliability"]["jobs"]:
        st.text(jobs_text(f.report["reliability"]))
    for entry in f.report["portfolios"]:
        result = entry["prospective"]
        done = result["sessions"]
        st.progress(min(1.0, done / needed), text=ui.plain(f"{entry['title']}: {done} / {needed} seans"))
        with st.expander("Ayrıntı"):
            missed = ", ".join(map(queries.day, result["missed_days"]))
            ui.strip(
                [
                    ("Kaçırılan seans", str(result["missed_sessions"]), missed[:60], "small"),
                    ("Oynaklık (yıllık)", percent(result["volatility"], 1), "net getiriden", "small"),
                    ("Sharpe", number(result["sharpe"]), "risksiz faiz 0", "small"),
                    ("Sortino", number(result["sortino"]), "risksiz faiz 0", "small"),
                ]
            )
            st.text(outlook(result))
    st.caption("Süre dolsa da onay otomatik değildir. Başka şartlar ve bir kişinin yazılı incelemesi de gerekir.")


def _colab(f: Frame) -> None:
    ws = f.ws
    st.header("1. Paketi hazırla")
    st.caption("Paket yalnızca listelenmiş Python dosyalarını içerir. Anahtar, .env veya Git geçmişi girmez.")
    entry = queries.freshness(f.db, ws.market)
    with st.form("colab", border=True):
        kinds = ["Yalnızca kod (sentetik deneme)"] + (["Kod ve bu modun verisi"] if entry else [])
        kind = st.radio("İçerik", kinds)
        permission = st.text_input(
            "Gerçek veri için bulutta işleme izni", max_chars=400,
            placeholder="İzni kim verdi, hangi belgede yazıyor?",
            help="Twelve Data verisi izin yazılsa da paketlenmez.",
        )  # fmt: skip
        if st.form_submit_button("Paketi hazırla", type="primary"):
            data = entry["name"] if entry and kind == kinds[-1] and len(kinds) > 1 else None
            try:
                st.session_state["package"] = actions.colab_package(ws, data, permission)
            except Exception as problem:
                st.session_state.pop("package", None)
                ui.error(ws, problem)
    package = st.session_state.get("package")
    if package:
        st.success("Paket hazır.")
        st.text(f"Klasör: {package['folder']}\nDosyalar: {', '.join(package['files'])}")
        st.text("KOD_SHA256 alanına yapıştırılacak özet:")
        st.code(package["sha256"], language=None)
    st.header("2. Colab'da çalıştır")
    st.link_button("Google Colab'ı aç", COLAB, icon=":material/open_in_new:")
    st.caption("Bağlantı yeni sekmede açılır. Dosyaları kendiniz yüklersiniz; panel hiçbir şey göndermez.")
    with st.expander("Adım adım Colab rehberi"):
        st.markdown(guide((REPOSITORY_ROOT / "docs" / "colab" / "kurulum.md").read_text(encoding="utf-8")))
    st.header("3. Modeli denetle ve içe aktar")
    st.caption("Yalnızca 07. defterin veya ana defterin yazdığı JSON dosyası. Pickle, .pt ve .pth dosyaları alınmaz.")
    with st.form("model", border=True):
        file = st.file_uploader("Model dosyası (JSON, en çok 25 MB)", type=["json"])
        digest = st.text_input("Defterin gösterdiği SHA-256 özeti", max_chars=80)
        left, right = st.columns(2)
        check = left.form_submit_button("Yalnızca denetle", width="stretch")
        keep = right.form_submit_button("Denetle ve içe aktar", type="primary", width="stretch")
    if (check or keep) and file is None:
        st.error("Önce model dosyasını seçin.")
    elif check or keep:
        try:
            with st.spinner("Dosya denetleniyor"):
                about = actions.model_upload(ws, file.getvalue(), digest, keep=keep)  # type: ignore[union-attr]
        except Exception as problem:
            ui.error(ws, problem)
        else:
            st.success("Model içe aktarıldı." if keep else "Özet ve içerik doğru. Dosya içe aktarılmadı.")
            origin = "sentetik veriyle" if about.get("is_synthetic") else "gerçek veriyle"
            st.text(
                f"{about['model_version']}: {about.get('market')} pazarı, {about.get('horizon')} seans, {origin} eğitildi. "
                "Durum: UNVALIDATED"
            )
    st.caption(
        f"Sanal portföyler kendi modellerini {HORIZON} seanslık ufukla eğitir. İçe aktarılan model araştırma içindir ve "
        "portföyleri değiştirmez."
    )


def guide(text: str) -> str:
    """Return our own guide without links to local files, which a browser cannot open."""
    text = re.sub(r"\[([^\]]+)\]\((?!https://)[^)]*\)", r"\1", text)
    return re.sub(r"^(#+) ", lambda found: f"###{found.group(1)[1:]} ", text, flags=re.M)
