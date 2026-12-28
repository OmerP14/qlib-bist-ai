"""The figures. One scale per plot; identity is given by the legend as well as by the colour."""

from typing import Mapping, Optional, Sequence, Tuple

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from .theme import ACCENT, DANGER, DOWN, FAINT, INK, LINE, SERIES, SOFT, UP, WARNING, style

CONFIG = {
    "displaylogo": False,
    "scrollZoom": False,
    "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"],
    "responsive": True,
}
_DATES = {"tickformat": "%d.%m.%y", "hoverformat": "%d.%m.%Y"}
_AVERAGES = {20: "#c98500", 50: "#9085e9", 200: "#3987e5"}


def _labels(index: pd.Index) -> list:
    return [f"{day:%d.%m.%Y}" for day in index]


def price_chart(table: pd.DataFrame, averages: Sequence[int], *, rsi: bool = True, macd: bool = True) -> go.Figure:
    """Candles and volume, with RSI and MACD in panels of their own."""
    parts = [("price", 0.56), ("volume", 0.14), *([("rsi", 0.15)] if rsi else []), *([("macd", 0.15)] if macd else [])]
    total = sum(size for _, size in parts)
    figure = make_subplots(
        rows=len(parts), cols=1, shared_xaxes=True, vertical_spacing=0.025, row_heights=[s / total for _, s in parts]
    )
    row = {name: number for number, (name, _) in enumerate(parts, start=1)}
    days = _labels(table.index)  # sessions as categories: no gaps for weekends and holidays
    figure.add_candlestick(
        x=days, open=table["open"], high=table["high"], low=table["low"], close=table["close"], name="Fiyat",
        increasing={"line": {"color": UP, "width": 1}, "fillcolor": UP},
        decreasing={"line": {"color": DOWN, "width": 1}, "fillcolor": DOWN}, row=1, col=1,
    )  # fmt: skip
    for window in averages:
        figure.add_scatter(
            x=days, y=table[f"average_{window}"], name=f"{window} günlük ort.", mode="lines",
            line={"color": _AVERAGES[window], "width": 1.6}, hovertemplate="%{y:,.2f}", row=1, col=1,
        )  # fmt: skip
    rising = (table["close"] >= table["open"]).to_numpy()
    figure.add_bar(
        x=days, y=table["volume"], name="Hacim", marker={"color": [UP if up else DOWN for up in rising], "opacity": 0.55},
        hovertemplate="%{y:,.0f}", showlegend=False, row=row["volume"], col=1,
    )  # fmt: skip
    if rsi:
        figure.add_scatter(
            x=days, y=table["rsi"], name="RSI 14", mode="lines", line={"color": ACCENT, "width": 1.5},
            hovertemplate="%{y:.1f}", showlegend=False, row=row["rsi"], col=1,
        )  # fmt: skip
        for level in (30, 70):
            figure.add_hline(y=level, line={"color": FAINT, "width": 1, "dash": "dot"}, row=row["rsi"], col=1)
        figure.update_yaxes(range=[0, 100], tickvals=[30, 70], row=row["rsi"], col=1)
    if macd:
        colors = [UP if value >= 0 else DOWN for value in table["histogram"].fillna(0)]
        figure.add_bar(
            x=days, y=table["histogram"], name="Fark", marker={"color": colors, "opacity": 0.55},
            hovertemplate="%{y:,.2f}", showlegend=False, row=row["macd"], col=1,
        )  # fmt: skip
        for name, title, color in (("macd", "MACD", ACCENT), ("signal", "Sinyal çizgisi", WARNING)):
            figure.add_scatter(
                x=days, y=table[name], name=title, mode="lines", line={"color": color, "width": 1.4},
                hovertemplate="%{y:,.2f}", showlegend=False, row=row["macd"], col=1,
            )  # fmt: skip
    style(figure, 430 + 95 * (len(parts) - 2))
    titles = {"volume": "Hacim", "rsi": "RSI 14", "macd": "MACD 12, 26, 9 (sarı: sinyal çizgisi)"}
    for name, title in titles.items():
        if name in row:
            axis = figure.get_subplot(row[name], 1).yaxis
            figure.add_annotation(
                text=title, x=0, xref="paper", xanchor="left", y=axis.domain[1], yref="paper", yanchor="top",
                showarrow=False, font={"size": 11, "color": SOFT}, bgcolor="rgba(17,27,43,.8)",
            )  # fmt: skip
    step = max(1, -(-len(days) // 5))
    figure.update_xaxes(
        type="category",
        rangeslider_visible=False,
        tickvals=days[::step],
        ticktext=[d[:6] + d[8:] for d in days[::step]],
        showgrid=False,
        tickangle=0,
    )
    figure.update_layout(bargap=0.25)
    return figure


def equity_chart(
    curves: Mapping[str, Tuple[str, pd.Series]],
    *,
    mark: Optional[Tuple[str, pd.Series]] = None,
    height: int = 330,
) -> go.Figure:
    """Compare accounts from a common start of 100. ``curves``: strategy name -> title and values."""
    figure = go.Figure()
    if mark is not None:
        title, values = mark
        figure.add_scatter(
            x=values.index, y=100 * values / values.iloc[0], name=title, mode="lines",
            line={"color": SOFT, "width": 1.6, "dash": "dot"}, hovertemplate="%{y:,.2f}",
        )  # fmt: skip
    for name, (title, values) in curves.items():
        figure.add_scatter(
            x=values.index, y=100 * values / values.iloc[0], name=title, mode="lines",
            line={"color": SERIES[name], "width": 2}, hovertemplate="%{y:,.2f}",
        )  # fmt: skip
    figure.add_hline(y=100, line={"color": LINE, "width": 1})
    figure.update_xaxes(**_DATES)
    return style(figure, height)


def drawdown_chart(curve: pd.Series, limit: float) -> go.Figure:
    """Show the distance from the highest value, with the limit that stops the portfolio."""
    figure = go.Figure()
    figure.add_scatter(
        x=curve.index, y=100 * curve, name="Zirveden düşüş", mode="lines", fill="tozeroy",
        line={"color": DANGER, "width": 1.6}, fillcolor="rgba(239,83,80,.16)", hovertemplate="%%{y:,.2f}",
    )  # fmt: skip
    figure.add_hline(
        y=-100 * limit, line={"color": WARNING, "width": 1, "dash": "dash"},
        annotation={"text": f"Durdurma sınırı −%{100 * limit:.0f}", "font": {"color": WARNING}, "xanchor": "left", "x": 0},
    )  # fmt: skip
    figure.update_yaxes(tickprefix="%", rangemode="tozero")
    figure.update_xaxes(**_DATES)
    return style(figure, 220, legend=False)


def share_bars(parts: Mapping[str, float], *, limit: Optional[float] = None) -> go.Figure:
    """Show shares of the account as bars, the largest on top."""
    items = sorted(parts.items(), key=lambda item: item[1])
    figure = go.Figure()
    figure.add_bar(
        x=[100 * value for _, value in items], y=[name for name, _ in items], orientation="h",
        marker={"color": [ACCENT if limit is None or value <= limit else DANGER for _, value in items], "cornerradius": 3},
        text=[f"%{100 * value:.1f}".replace(".", ",") for _, value in items], textposition="outside",
        textfont={"color": INK}, hovertemplate="%{y}: %%{x:,.1f}<extra></extra>", cliponaxis=False,
    )  # fmt: skip
    if limit is not None:
        figure.add_vline(x=100 * limit, line={"color": INK, "width": 1, "dash": "dash"})
    style(figure, max(150, 28 * len(items) + 40), legend=False)
    top = 100 * max([limit or 0, *(value for _, value in items)], default=1)
    figure.update_xaxes(tickprefix="%", range=[0, 1.18 * top])
    figure.update_yaxes(side="left", showgrid=False, type="category")
    return figure.update_layout(bargap=0.35, hovermode="closest")


def interval_chart(rows: Sequence[Tuple[str, float, float, float]]) -> go.Figure:
    """Show estimates with their 95% intervals: title, estimate, low, high, as fractions."""
    figure, rows = go.Figure(), list(rows)[::-1]
    figure.add_scatter(
        x=[100 * value for _, value, _, _ in rows], y=[title for title, *_ in rows], mode="markers",
        marker={"color": ACCENT, "size": 10, "line": {"color": INK, "width": 1}},
        error_x={
            "type": "data", "symmetric": False, "color": SOFT, "thickness": 2, "width": 5,
            "array": [100 * (high - value) for _, value, _, high in rows],
            "arrayminus": [100 * (value - low) for _, value, low, _ in rows],
        },
        customdata=[[100 * low, 100 * high] for _, _, low, high in rows],
        hovertemplate="%{y}: %%{x:,.1f} (%%{customdata[0]:,.1f} ile %%{customdata[1]:,.1f})<extra></extra>",
    )  # fmt: skip
    figure.add_vline(x=0, line={"color": WARNING, "width": 1})
    style(figure, 40 * len(rows) + 60, legend=False)
    figure.update_xaxes(tickprefix="%")
    figure.update_yaxes(side="left", type="category")
    return figure.update_layout(hovermode="closest")
