"""Risk Merkezi."""

import json
from typing import Any, Dict

import pandas as pd
import streamlit as st

from qlib_bist.paper_trading.reports import RISK_NOTE, number, percent

from .. import actions, charts, queries, ui
from ..frame import Frame, halt_button, unavailable

_PROFILES = {"conservative": "Temkinli", "balanced": "Dengeli", "aggressive_research": "Agresif araştırma"}


def show(f: Frame) -> None:
    ws = f.ws
    _halts(f)
    row = f.choose("risk")
    if row is None:
        unavailable(f) if f.context is None else ui.empty("Henüz sanal portföy yok", "İlk döngü altı portföyü açar.")
        return
    found = queries.exposure(f.db, row, f.context)
    if found is None or found["value"] is None:
        reason = found["warnings"][0]["message"] if found and found["warnings"] else "Güncel fiyat veya değerleme yok."
        ui.empty("Risk ölçülemedi", reason)
    else:
        _measured(f, row, found)
    st.header("Risk olayları")
    events = queries.risk_events(f.db, ws.market, portfolio=row["id"])
    ui.table(
        events,
        {"session": ("Seans", ui.DAY), "portfolio": ("Kapsam", None), "message": ("Olay", None)},
        key="risk-events",
        nothing="Kayıtlı risk olayı yok.",
    )
    st.caption(RISK_NOTE)


def _halts(f: Frame) -> None:
    ws, active = f.ws, queries.halts(f.db, f.ws.market)
    st.header("Acil durdurma")
    if not active:
        st.caption("Etkin durdurma yok.")
    for row in active:
        left, right = st.columns([4, 1], vertical_alignment="center")
        left.text(f"{row['title']}: {row['reason']} ({queries.day(row['since'])})")
        if right.button("Durdurmayı kaldır", key=f"release-{row['scope']}", width="stretch"):
            text = (
                f"Durdurma nedeni: {row['reason']}. Kaldırırsanız yeni sanal emirlere yeniden izin verilir. "
                "İşlem, nedeninizle birlikte denetim kaydına yazılır."
            )
            scope = row["scope"]
            ui.ask(
                ws, "Durdurmayı kaldır", text, "Durdurmayı kaldır",
                lambda reason, phrase, scope=scope: actions.release(ws, scope, reason, phrase),
                phrase=True, reason=True,
            )  # fmt: skip
    place, _ = st.columns([1, 3])
    halt_button(f, "risk", place)
    log = queries.audit(f.db, actions=("acil durdurma", "durdurma kaldırıldı"), limit=20)
    if len(log):
        with st.expander("Durdurma kayıtları"):
            log["detail"] = [_detail(text) for text in log["detail"]]
            ui.table(
                log, {"at": ("Tarih", ui.DAY), "action": ("İşlem", None), "detail": ("Neden", None)}, key="halt-log"
            )


def _detail(text: str) -> str:
    try:
        content = json.loads(text)
    except ValueError:
        return text
    return str(content.get("reason", text)) if isinstance(content, dict) else text


def _measured(f: Frame, row: Dict[str, Any], found: Dict[str, Any]) -> None:
    profile = found["profile"]
    name = _PROFILES.get(profile.name, profile.name)
    drawdown, daily = found["drawdown"], found["daily_return"]
    high = found["highest_correlation"]
    ui.strip(
        [
            ("Risk profili", name, f"sürüm {row['version']}, dondurulmuş", "small"),
            ("Nakit oranı", percent(found["cash_share"], 1), f"en az {percent(profile.min_cash, 0)}", ""),
            ("Zirveden düşüş", ui.signed(drawdown), f"sınır {percent(profile.max_drawdown, 0)}", ""),
            (
                "Son günün değişimi",
                ui.signed(daily),
                f"kayıp sınırı {percent(profile.daily_loss_limit, 0)}",
                ui.direction(daily),
            ),
            ("Yıllık oynaklık", percent(found["volatility"], 1), f"eşik {percent(profile.max_volatility, 0)}", ""),
            ("En yüksek korelasyon", number(high) if high is not None else "yok", "iki pozisyon arasında", ""),
        ]
    )
    if found["warnings"]:
        st.header("Aşılan sınırlar")
        ui.items([(warning["message"], queries.day(found["session"])) for warning in found["warnings"]], "")
    left, right = st.columns(2, gap="medium")
    with left:
        st.header("Sınır kullanımı")
        ui.meters(
            [
                ("Zirveden düşüş", max(0.0, -drawdown), profile.max_drawdown),
                ("Günlük kayıp", max(0.0, -daily), profile.daily_loss_limit),
                ("Nakit", found["cash_share"], profile.min_cash),
            ],
            least=["Nakit"],
        )
        st.header("Sektör yoğunlaşması")
        titles = {"?": "Sektörü bilinmeyen"}
        sectors = sorted(found["sectors"].items(), key=lambda item: -item[1])
        ui.meters([(titles.get(code, code), weight, profile.max_sector) for code, weight in sectors])
    with right:
        st.header("Hisse ağırlıkları")
        if found["positions"]:
            st.plotly_chart(
                charts.share_bars(found["positions"], limit=profile.max_position),
                theme=None, config=charts.CONFIG, key="risk-positions",
            )  # fmt: skip
        else:
            ui.empty("Açık pozisyon yok", "Hesap tamamen nakitte.")
    st.header("Likidite kısıtları")
    orders = queries.orders(f.db, row["id"])
    limited = orders[orders["reasons"].str.contains('"liquidity"|"missing_volume"')] if len(orders) else pd.DataFrame()
    st.caption(f"Bir emir, ortalama günlük hacmin {percent(profile.max_participation, 1)} payını aşamaz.")
    ui.table(
        limited,
        {"target_session": ("Seans", ui.DAY), "instrument": ("Hisse", None), "explanation": ("Açıklama", None)},
        key="liquidity",
        nothing="Likidite nedeniyle küçültülen veya reddedilen emir yok.",
    )
