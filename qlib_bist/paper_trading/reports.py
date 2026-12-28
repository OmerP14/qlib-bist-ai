"""Daily, weekly and monthly reports in Turkish.

``build_report`` returns plain data, so that a dashboard or a message service can
show the same content later; both would implement ``ReportSink``. For now reports
are only written to local files.
"""

import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol

import numpy as np

from qlib_bist.models.governance import Requirements

from .clock import MarketClock
from .database import Database, stamp
from .engine import ALL, active_portfolios
from .market import DATA_UNAVAILABLE, MarketContext
from .monitoring import attendance, reliability, risk_adjusted, running_since
from .strategies import BY_NAME, HORIZON, model_drift

STATUS_TITLES = {
    "BEKLIYOR": "bekliyor",
    "REDDEDILDI": "reddedildi",
    "GERCEKLESTI": "gerçekleşti",
    "KISMEN": "kısmen gerçekleşti",
    "GERCEKLESMEDI": "gerçekleşmedi",
    "IPTAL": "iptal edildi",
}
KINDS = {
    "gunluk": ("Günlük rapor", "Günün"),
    "haftalik": ("Haftalık rapor", "Haftanın"),
    "aylik": ("Aylık rapor", "Ayın"),
}
DISCLAIMER = (
    "Bu rapor sanal parayla yapılan bir simülasyondur. Gerçek para, gerçek emir ve gerçek kazanç yoktur; "
    "yatırım tavsiyesi değildir."
)
COST_NOTE = "Komisyon ve kayma oranları varsayımdır; doğrulanmış bir aracı kurum tarifesi değildir."
RISK_NOTE = (
    "Risk yalnızca gün sonu fiyatlarıyla ölçülür. Gün içindeki kayıplar görülmez ve sınırlar kesin bir azami "
    "zarar garantisi vermez."
)


@dataclass(frozen=True)
class Report:
    """Content of one report. Amounts are in the currency of the market; currencies are never added up."""

    kind: str  # a key of ``KINDS``
    market: str
    currency: str
    session: Optional[str]
    created_at: str
    is_synthetic: bool
    market_status: str
    data_state: str
    data_session: Optional[str]
    labels: List[str]
    halts: List[str]
    data_events: List[str]
    portfolios: List[Dict[str, Any]] = field(default_factory=list)
    reliability: Optional[Dict[str, int]] = None  # of the daily jobs since the oldest portfolio began

    def to_dict(self) -> Dict[str, Any]:
        return {**asdict(self), "disclaimer": DISCLAIMER, "notes": [COST_NOTE, RISK_NOTE]}


class ReportSink(Protocol):
    """A place that reports are delivered to."""

    def deliver(self, report: Report) -> str:
        """Hand over the report and return where it can be found."""


def _rank_ic(db: Database, portfolio: int, context: Optional[MarketContext]) -> Dict[str, Any]:
    """Compare the ranks given in advance with the returns that followed, once the period is over."""
    if context is None:
        return {"decisions": 0, "rank_ic": None}
    opens = context.history.open * context.history.share_ratio.cumprod()
    values = []
    for row in db.rows("SELECT session FROM decisions WHERE portfolio_id = ? ORDER BY session", [portfolio]):
        day = date.fromisoformat(row["session"])
        if day not in opens.index or opens.index.get_loc(day) + 1 + HORIZON >= len(opens):
            continue
        start = opens.index.get_loc(day) + 1
        later = opens.iloc[start + HORIZON] / opens.iloc[start] - 1
        given = db.rows(
            "SELECT instrument, score FROM signals WHERE portfolio_id = ? AND session = ?", [portfolio, row["session"]]
        )
        pairs = [(s["score"], later[s["instrument"]]) for s in given if s["instrument"] in later.index]
        scores, returns = (np.array(side, dtype=float) for side in zip(*pairs)) if pairs else (np.empty(0),) * 2
        known = np.isfinite(scores) & np.isfinite(returns)
        if known.sum() >= 5:
            ranks = [np.argsort(np.argsort(side[known])) for side in (scores, returns)]
            values.append(float(np.corrcoef(*ranks)[0, 1]))
    return {"decisions": len(values), "rank_ic": float(np.mean(values)) if values else None}


def _count(db: Database, query: str, values: List[Any]) -> int:
    row = db.one(f"SELECT count(*) AS n FROM {query}", values)
    return row["n"] if row else 0


def prospective(
    db: Database,
    row: Dict[str, Any],
    context: Optional[MarketContext],
    models: Optional[Path] = None,
    *,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Summarise what happened after the strategy version was frozen.

    This is evidence for a person. It never changes the status of a model. ``now`` reveals sessions
    that nobody has processed yet; see ``monitoring.attendance``.
    """
    values = db.rows(
        "SELECT session, value, benchmark FROM valuations WHERE portfolio_id = ? ORDER BY session", [row["id"]]
    )
    account = [row["capital"], *(value["value"] for value in values[1:])]
    marks = [value["benchmark"] for value in values]
    sessions, needed = max(0, len(values) - 1), Requirements().forward_sessions
    present = attendance(db, row, now)
    excess, interval = None, None
    if sessions and all(mark is not None for mark in marks):
        excess = (account[-1] / account[0]) - (marks[-1] / marks[0])
        daily = np.diff(np.log(account)) - np.diff(np.log(np.array(marks, dtype=float)))
        if len(daily) >= 20:
            error = 1.96 * float(np.std(daily, ddof=1)) / len(daily) ** 0.5
            interval = [(float(np.mean(daily)) - error) * 252, (float(np.mean(daily)) + error) * 252]
    result = {
        "evaluation_start": row["evaluation_start"],
        **present,
        "required_sessions": needed,
        "enough": present["sessions"] >= needed,
        "net_return": account[-1] / account[0] - 1,  # after commission and slippage
        "benchmark_return": marks[-1] / marks[0] - 1 if marks and None not in (marks[0], marks[-1]) else None,
        "excess": excess,
        "yearly_excess_interval": interval,
        "max_drawdown": float(np.min(np.array(account) / np.maximum.accumulate(account)) - 1),
        **risk_adjusted(db, row),
        "costs": _costs(db, row["id"], values[-1]["session"] if values else ""),
        "data_problems": _count(
            db, "data_events WHERE market = ? AND session >= ?", [row["market"], row["first_session"]]
        ),
        "risk_violations": _count(db, "risk_events WHERE portfolio_id = ?", [row["id"]]),
        "rejected_orders": _count(db, "orders WHERE portfolio_id = ? AND outcome = 'REJECTED'", [row["id"]]),
        "review_required": True,
    }
    if row["model_version"]:
        result.update(_rank_ic(db, row["id"], context))
        drift = model_drift(models, row["model_version"], context) if context and models else None
        result["drift_input"], result["drift"] = drift or (None, None)
        result["drift_limit"] = Requirements().max_drift
    return result


def _costs(db: Database, portfolio: int, session: str) -> float:
    row = db.one(
        """SELECT total(e.commission + e.slippage) AS costs FROM executions e JOIN orders o ON o.id = e.order_id
           WHERE o.portfolio_id = ? AND e.session <= ?""",
        [portfolio, session],
    )
    return float(row["costs"]) if row else 0.0


def _portfolio(
    db: Database,
    row: Dict[str, Any],
    session: str,
    since: str,
    context: Optional[MarketContext],
    models: Optional[Path],
    now: datetime,
) -> Dict[str, Any]:
    values = db.rows(
        "SELECT * FROM valuations WHERE portfolio_id = ? AND session <= ? ORDER BY session", [row["id"], session]
    )
    last = values[-1]
    before = [value for value in values if value["session"] < since]
    earlier = before[-1] if before else None
    base = earlier["value"] if earlier else row["capital"]
    positions = []
    for position in db.rows("SELECT * FROM positions WHERE portfolio_id = ? ORDER BY instrument", [row["id"]]):
        price = context.view(date.fromisoformat(last["session"])).price.get(position["instrument"]) if context else None
        worth = None if price is None else price * position["shares"]
        positions.append(
            {
                "instrument": position["instrument"],
                "shares": position["shares"],
                "average_cost": position["average_cost"],
                "price": price,
                "value": worth,
                "weight": None if worth is None else worth / last["value"],
            }
        )
    orders = db.rows(
        """SELECT * FROM orders WHERE portfolio_id = ? AND (decision_session BETWEEN ? AND ?
           OR (target_session BETWEEN ? AND ? AND status <> 'REDDEDILDI')) ORDER BY id""",
        [row["id"], since, session, since, session],
    )
    trades = db.rows(
        """SELECT e.*, o.instrument FROM executions e JOIN orders o ON o.id = e.order_id
           WHERE o.portfolio_id = ? AND e.session BETWEEN ? AND ? ORDER BY e.id""",
        [row["id"], since, session],
    )
    costs = db.one(
        """SELECT total(e.commission) AS commission, total(e.slippage) AS slippage
           FROM executions e JOIN orders o ON o.id = e.order_id WHERE o.portfolio_id = ? AND e.session <= ?""",
        [row["id"], session],
    )
    assert costs is not None
    benchmark = None
    first_mark = values[0]["benchmark"]
    if first_mark and last["benchmark"]:
        benchmark = last["benchmark"] / first_mark - 1
    events = db.rows(
        "SELECT session, message FROM risk_events WHERE portfolio_id = ? AND session BETWEEN ? AND ? ORDER BY id",
        [row["id"], since, session],
    )
    halt = db.one("SELECT reason FROM halts WHERE scope = ?", [str(row["id"])])
    return {
        "id": row["id"],
        "name": row["name"],
        "title": BY_NAME[row["name"]].title,
        "version": row["version"],
        "config_sha256": row["config_sha256"],
        "model_version": row["model_version"],
        "model_status": row["model_status"],
        "session": last["session"],
        "value": last["value"],
        "settled_cash": last["settled_cash"],
        "unsettled_cash": last["unsettled_cash"],
        "period_profit": last["value"] - base,
        "period_return": last["value"] / base - 1,
        "total_profit": last["value"] - row["capital"],
        "total_return": last["value"] / row["capital"] - 1,
        "benchmark_return": benchmark,
        "drawdown": last["drawdown"],
        "commission": costs["commission"],
        "slippage": costs["slippage"],
        "stale_positions": last["stale_positions"],
        "positions": positions,
        "proposed": [
            {
                "instrument": order["instrument"],
                "requested": order["requested"],
                "approved": order["approved"],
                "target_session": order["target_session"],
                "status": order["status"],
                "explanation": order["explanation"],
                "result": order["result"],
            }
            for order in orders
        ],
        "trades": [
            {key: trade[key] for key in ("session", "instrument", "shares", "price", "commission", "slippage")}
            for trade in trades
        ],
        "risk_events": [f"{event['session']}: {event['message']}" for event in events],
        "halt": halt["reason"] if halt else None,
        "prospective": prospective(db, row, context, models, now=now),
    }


def build_report(
    db: Database,
    clock: MarketClock,
    now: datetime,
    *,
    context: Optional[MarketContext],
    kind: str = "gunluk",
    models: Optional[Path] = None,
) -> Report:
    """Collect the state of one market. ``context`` is ``None`` if there are no data.

    ``models`` is the folder with the model files; without it, drift is not measured.
    """
    rows = active_portfolios(db, clock.market.code)
    last = db.one(
        """SELECT max(session) AS s FROM valuations v JOIN portfolios p ON p.id = v.portfolio_id
           WHERE p.market = ? AND p.closed_at IS NULL""",
        [clock.market.code],
    )
    session = last["s"] if last else None
    newest = clock.latest_ready(now)
    since = session
    if session and kind != "gunluk":
        day = date.fromisoformat(session)
        since = str(day.replace(day=1) if kind == "aylik" else day - timedelta(days=day.weekday()))
    begun = running_since(db, clock.market.code)
    if context is None:
        state, labels = f"{DATA_UNAVAILABLE}: izinli fiyat verisi yok", []
    else:
        behind = clock.between(context.last_session, newest)
        state = "güncel" if behind == 0 else f"{behind} seans geride; yeni emir önerilmez"
        labels = context.labels
    halts = [f"Tüm portföyler: {row['reason']}" for row in db.rows("SELECT * FROM halts WHERE scope = ?", [ALL])]
    events = db.rows(
        "SELECT DISTINCT session, message FROM data_events WHERE market = ? AND session >= ? ORDER BY session, message",
        [clock.market.code, since or str(newest)],
    )
    valued = {row["portfolio_id"] for row in db.rows("SELECT DISTINCT portfolio_id FROM valuations")}
    portfolios = [
        _portfolio(db, row, str(session), str(since), context, models, now)
        for row in rows
        if row["id"] in valued and session
    ]
    return Report(
        kind=kind,
        market=clock.market.code,
        currency=clock.market.currency,
        session=session,
        created_at=stamp(now),
        is_synthetic=any(row["is_synthetic"] for row in rows) or bool(context and context.data.is_synthetic),
        market_status=clock.status(now),
        data_state=state,
        data_session=None if context is None else str(context.last_session),
        labels=labels,
        halts=halts,
        data_events=[f"{event['session']}: {event['message']}" for event in events],
        portfolios=portfolios,
        reliability=reliability(db, clock.market.code, begun) if begun else None,
    )


def number(value: Optional[float], digits: int = 2) -> str:
    """Format a number the Turkish way: 1.234,56."""
    if value is None:
        return "yok"
    return f"{value:,.{digits}f}".translate(str.maketrans(",.", ".,"))


def percent(value: Optional[float], digits: int = 2) -> str:
    return "yok" if value is None else f"%{number(value * 100, digits)}"


def _table(header: List[str], rows: List[List[str]]) -> List[str]:
    lines = [header, ["---"] * len(header), *rows]
    return ["| " + " | ".join(cell.replace("|", "/") for cell in line) + " |" for line in lines] + [""]


def outlook(p: Dict[str, Any]) -> str:
    """Describe the prospective evaluation in Turkish."""
    if not p["counts"]:
        text = (
            f"Sentetik tekrar: {p['processed']} uydurma seans işlendi. İleriye dönük izlemeye sayılmaz: "
            f"0/{p['required_sessions']} seans."
        )
    else:
        text = (
            f"İleriye dönük izleme {p['evaluation_start']} tarihinde başladı: "
            f"{p['sessions']}/{p['required_sessions']} seans."
        )
    if p["missed_sessions"]:
        text += f" Kaçırılan seans: {p['missed_sessions']}; bunlar sayılmaz."
    text += (
        " Sonuç çıkarmak için henüz erken."
        if not p["enough"]
        else " Süre doldu; bu tek başına doğrulama değildir, bir kişinin incelemesi gerekir."
    )
    text += (
        f" Net getiri {percent(p['net_return'])}, endeks {percent(p['benchmark_return'])}, en büyük düşüş "
        f"{percent(p['max_drawdown'])}, maliyet {number(p['costs'])}; veri sorunu {p['data_problems']}, "
        f"risk uyarısı {p['risk_violations']}, reddedilen emir {p['rejected_orders']}."
    )
    if p["volatility"] is not None:
        text += f" Yıllık oynaklık {percent(p['volatility'], 1)}, Sharpe {number(p['sharpe'])}, Sortino {number(p['sortino'])}."
    if p["yearly_excess_interval"]:
        low, high = p["yearly_excess_interval"]
        text += f" Endekse göre yıllık fark için yaklaşık %95 aralık: {percent(low, 1)} ile {percent(high, 1)}."
    if "rank_ic" in p:
        text += f" Süresi dolan karar: {p['decisions']}; ortalama sıra korelasyonu: {number(p['rank_ic'], 3)}."
        if p.get("drift") is None:
            text += " Model kayması ölçülemedi."
        else:
            state = "sınırın üstünde, model gözden geçirilmeli" if p["drift"] > p["drift_limit"] else "sınırın altında"
            text += f" Model kayması {number(p['drift'])} ({p['drift_input']}), {state}."
    return text


def jobs_text(r: Dict[str, int]) -> str:
    """Describe in Turkish how reliably the daily jobs ran."""
    return (
        f"Zamanlanmış işler: {r['jobs']} işin {r['completed']} tanesi tamamlandı ({r['repeated']} tanesi yeniden denenerek); "
        f"hata {r['failed']}, yarıda kalan {r['interrupted']}, bekleyen {r['waiting']}."
    )


def to_markdown(report: Report) -> str:
    """Write the report for a person."""
    r = report
    title, period = KINDS[r.kind]
    lines = [f"# {title}: {r.market}, {r.session or 'henüz seans yok'}", "", f"**{DISCLAIMER}**", ""]
    if r.is_synthetic:
        lines += ["**SENTETİK VERİ. Bu sayılar uydurma fiyatlardan üretildi.**", ""]
    lines += [f"- Piyasa: {r.market_status}", f"- Veri durumu: {r.data_state} (son seans: {r.data_session or 'yok'})"]
    lines += [f"- ACİL DURDURMA: {text}" for text in r.halts]
    lines += [f"- {text}" for text in r.labels]
    if r.reliability and r.reliability["jobs"]:
        lines.append(f"- {jobs_text(r.reliability)}")
    lines.append("")
    if r.portfolios:
        rows = [
            [
                p["title"],
                number(p["value"]),
                number(p["settled_cash"] + p["unsettled_cash"]),
                f"{number(p['period_profit'])} ({percent(p['period_return'])})",
                f"{number(p['total_profit'])} ({percent(p['total_return'])})",
                percent(p["benchmark_return"]),
                percent(p["drawdown"]),
                number(p["commission"] + p["slippage"]),
                p["model_status"] or "kural (model yok)",
            ]
            for p in r.portfolios
        ]
        header = ["Portföy", f"Değer ({r.currency})", "Nakit", f"{period} sanal K/Z", "Toplam sanal K/Z"]
        lines += ["## Özet", "", *_table([*header, "Endeks", "Zirveden düşüş", "Toplam maliyet", "Model durumu"], rows)]
        lines += ["Tablo bir sıralama veya seçim önerisi değildir. Portföyler birbirinden bağımsızdır.", ""]
    for p in r.portfolios:
        lines += [f"## {p['title']} (sürüm {p['version']})", ""]
        if p["halt"]:
            lines += [f"**DURDURULDU:** {p['halt']}", ""]
        if p["model_status"]:
            lines += [f"Model `{p['model_version']}`: **{p['model_status']}**. Araştırma amaçlıdır.", ""]
        due = f", takas bekleyen {number(p['unsettled_cash'])}" if p["unsettled_cash"] else ""
        lines += [
            f"Kullanılabilir nakit {number(p['settled_cash'])} {r.currency}{due}. {outlook(p['prospective'])}",
            "",
        ]
        if p["positions"]:
            rows = [
                [
                    q["instrument"],
                    number(q["shares"], 0),
                    number(q["average_cost"]),
                    number(q["price"]),
                    number(q["value"]),
                    percent(q["weight"], 1),
                ]
                for q in p["positions"]
            ]
            lines += ["### Açık pozisyonlar", ""]
            lines += _table(["Hisse", "Adet", "Ortalama maliyet", "Son fiyat", "Değer", "Ağırlık"], rows)
        if p["trades"]:
            rows = [
                [
                    t["session"],
                    t["instrument"],
                    "alım" if t["shares"] > 0 else "satım",
                    number(abs(t["shares"]), 0),
                    number(t["price"]),
                    number(t["commission"] + t["slippage"]),
                ]
                for t in p["trades"]
            ]
            lines += ["### Gerçekleşen sanal işlemler", ""]
            lines += _table(["Seans", "Hisse", "Yön", "Adet", "Fiyat", "Maliyet"], rows)
        accepted = [order for order in p["proposed"] if order["approved"]]
        rejected = [order for order in p["proposed"] if not order["approved"]]
        if accepted:
            rows = [
                [
                    order["target_session"],
                    order["instrument"],
                    number(order["requested"], 0),
                    number(order["approved"], 0),
                    " ".join(filter(None, [STATUS_TITLES[order["status"]], order["result"]])),
                ]
                for order in accepted
            ]
            lines += ["### Önerilen sanal emirler", ""]
            lines += _table(["Seans", "Hisse", "İstenen", "Onaylanan", "Durum"], rows)
        if rejected:
            lines += ["### Reddedilen emirler", "", *(f"- {order['explanation']}" for order in rejected), ""]
        if p["risk_events"]:
            lines += ["### Risk uyarıları", "", *(f"- {text}" for text in p["risk_events"]), ""]
    if r.data_events:
        lines += ["## Veri uyarıları", "", *(f"- {text}" for text in r.data_events), ""]
    return "\n".join([*lines, "---", "", COST_NOTE, "", RISK_NOTE, ""])


class FileSink:
    """Writes every report as Markdown for people and JSON for programs. A repeated report replaces the older one."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)

    def deliver(self, report: Report) -> str:
        self.folder.mkdir(parents=True, exist_ok=True)
        prefix = "SENTETIK-" if report.is_synthetic else ""
        path = self.folder / f"{prefix}{report.market}-{report.session or report.created_at[:10]}-{report.kind}.md"
        contents = {path: to_markdown(report)}
        contents[path.with_suffix(".json")] = json.dumps(report.to_dict(), ensure_ascii=False, indent=2)
        for target, text in contents.items():
            temporary = target.with_suffix(target.suffix + ".tmp")
            temporary.write_text(text, encoding="utf-8")
            temporary.replace(target)
        return str(path)
