"""Habits & prices page: how often and how much per purchase, and how prices change.

Blocks, top to bottom:
- Category picker ("Усі витрати" or one category; Food & Drink by default) - drives every block below
  except the "average check by category" chart, which shows all categories and picks one on click.
- KPI tiles: average check, number of purchases, and why spending changed (more purchases vs pricier ones),
  each against the previous period of the same length.
- Average check by category.
- Count x check: purchases and average check per year / quarter / month.
- Prices in UAH vs USD: average check as an index, to see how much of the growth is the hryvnia.
- Weekdays: where in the week the money goes and the average check per day.
- Top merchants (from Mono statements), for the picked category.
- Mono cashback (from the statements; never added to income).
- Currency exchanges between own wallets vs the NBU rate.
- Charity: donations per period and as a share of income.

All calculations live in ``findash.habits``.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, ctx, dcc, html, no_update
from plotly.subplots import make_subplots

from ... import habits as h
from ...metrics import filter_tx, previous_period
from ..filters import Filters
from ..fmt import money, percent
from ..theme import T, money_axis, themed

TITLE = "Звички й ціни"

ALL = "__all__"
DEFAULT_CATEGORY = "Food & Drink"
GRAPH_CONFIG = {"displayModeBar": False, "locale": "uk"}
GAP = " "
FREQ_TEXT = {"Y": "роками", "Q": "кварталами", "M": "місяцями"}


def _category(value) -> str | None:
    return None if not value or value == ALL else value


def _scope(category: str | None) -> str:
    return category or "Усі витрати"


# ---------- shared chart bits ----------

def _layout_base(**kw) -> dict:
    base = dict(margin=dict(l=8, r=8, t=8, b=8), paper_bgcolor=T.surface, plot_bgcolor=T.surface,
                font=dict(family=T.font, size=12, color=T.text),
                hoverlabel=dict(bgcolor=T.surface, bordercolor=T.border, font=dict(color=T.text, family=T.font)),
                showlegend=False, dragmode=False, separators=", ",
                template="plotly_dark" if T.dark else "plotly_white")
    base.update(kw)
    return base


def empty_figure(message: str, height: int = 200) -> go.Figure:
    fig = go.Figure(layout=_layout_base(height=height, xaxis=dict(visible=False), yaxis=dict(visible=False)))
    fig.add_annotation(text=message, showarrow=False, font=dict(color=T.text_2, size=13))
    return fig


def _label_font() -> dict:
    return dict(color=T.text, size=12, weight=500)


def _bucket_labels(table: pd.DataFrame) -> list[str]:
    return [h.bucket_label(p) + ("*" if part else "") for p, part in zip(table["period"], table["partial"])]


# ---------- figures (pure functions, tested on synthetic data) ----------

def check_bars(table: pd.DataFrame, currency: str, selected: str | None = None) -> go.Figure:
    """Average check per category, largest on top; the picked category is highlighted."""
    if table.empty:
        return empty_figure("Немає витрат за вибраний період")
    table = table.iloc[::-1]
    colors = [T.expense if not selected or c == selected else T.muted for c in table["category"]]
    labels = [f"{GAP}{money(m, currency)} · {n} покуп." for m, n in zip(table["mean"], table["count"])]
    hover = [f"<b>{c}</b><br>Середній чек: {money(m, currency)}<br>Медіана: {money(md, currency)}<br>"
             f"Покупок: {n} · разом {money(a, currency)}"
             for c, m, md, n, a in zip(table["category"], table["mean"], table["median"], table["count"],
                                       table["amount"])]
    fig = go.Figure(go.Bar(
        x=table["mean"], y=table["category"], orientation="h", marker=dict(color=colors, cornerradius=2),
        text=labels, textposition="outside", cliponaxis=False, textfont=_label_font(),
        customdata=table["category"], hovertext=hover, hoverinfo="text"))
    fig.update_layout(_layout_base(height=max(220, 26 * len(table) + 20), bargap=0.4,
                                   margin=dict(l=8, r=140, t=4, b=4)))
    fig.update_xaxes(visible=False, range=[0, table["mean"].max() * 1.02])
    fig.update_yaxes(automargin=True, ticks="", ticklabelstandoff=10,
                     tickfont=dict(color=T.text, size=12, weight=500))
    return fig


def count_check_figure(table: pd.DataFrame, currency: str) -> go.Figure:
    """Two panels on one time axis: purchases (bars) and average check (line). Spending = both multiplied."""
    if table.empty or not table["count"].sum():
        return empty_figure("Немає покупок за вибраний період", height=320)
    x = _bucket_labels(table)
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.14,
                        subplot_titles=("Кількість покупок", "Середній чек"))
    bar_colors = [T.muted if p else T.expense for p in table["partial"]]
    fig.add_trace(go.Bar(
        x=x, y=table["count"], marker=dict(color=bar_colors, cornerradius=2), text=table["count"],
        textposition="outside", cliponaxis=False, textfont=dict(color=T.text_2, size=11),
        hovertext=[f"<b>{lab}</b><br>Покупок: {n}<br>Разом: {money(a, currency)}"
                   for lab, n, a in zip(x, table["count"], table["amount"])], hoverinfo="text"), row=1, col=1)
    fig.add_trace(go.Scatter(
        x=x, y=table["mean"], mode="lines+markers+text", line=dict(color=T.expense, width=2),
        marker=dict(size=7, color=[T.surface if p else T.expense for p in table["partial"]],
                    line=dict(color=T.expense, width=2)),
        text=[money(m, currency) if pd.notna(m) else "" for m in table["mean"]], textposition="top center",
        textfont=dict(color=T.text, size=11), cliponaxis=False,
        hovertext=[f"<b>{lab}</b><br>Середній чек: {money(m, currency)}" for lab, m in zip(x, table["mean"])],
        hoverinfo="text"), row=2, col=1)
    fig.update_layout(_layout_base(height=380, bargap=0.35, margin=dict(l=8, r=8, t=28, b=8)))
    fig.update_annotations(font=dict(size=12, color=T.text_2), x=0, xanchor="left")
    fig.update_yaxes(visible=False, row=1, col=1, range=[0, table["count"].max() * 1.25])
    top = float(table["mean"].max()) if table["mean"].notna().any() else 1.0
    fig.update_yaxes(row=2, col=1, gridcolor=T.grid, zeroline=False, tickfont=dict(color=T.text_2, size=11),
                     range=[0, top * 1.3])
    money_axis(fig, 0.0, top * 1.2, currency)
    fig.update_xaxes(ticks="", showgrid=False, tickfont=dict(color=T.text_2))
    return fig


def prices_figure(table: pd.DataFrame) -> go.Figure:
    """Median check as an index (base period = 100) in hryvnias and in dollars."""
    if len(table) < 2:
        return empty_figure("Потрібно щонайменше два періоди з покупками", height=300)
    x = _bucket_labels(table)
    fig = go.Figure()
    series = [("uah", "у гривнях", T.text, "solid"), ("usd", "у доларах", T.income, "dash")]
    for cur, name, color, dash in series:
        idx = table[f"index_{cur}"]
        hover = [f"<b>{lab}</b> · {name}<br>Медіанний чек: {money(m, cur)}<br>"
                 f"{percent(i / 100 - 1, signed=True)} до бази · покупок: {n}"
                 for lab, m, i, n in zip(x, table[f"median_{cur}"], idx, table["count"])]
        fig.add_trace(go.Scatter(x=x, y=idx, name=name, mode="lines+markers", line=dict(color=color, width=2,
                                 dash=dash), marker=dict(size=6, color=color), hovertext=hover, hoverinfo="text"))
        last = idx.iloc[-1]
        other = table["index_usd" if cur == "uah" else "index_uah"].iloc[-1]
        fig.add_annotation(x=x[-1], y=last, text=f"{name} {percent(last / 100 - 1, signed=True)}",
                           showarrow=False, xanchor="left", xshift=8, yshift=9 if last >= other else -9,
                           font=dict(color=color, size=12, weight=600))
    fig.add_hline(y=100, line=dict(color=T.axis, width=1))
    fig.update_layout(_layout_base(height=300, margin=dict(l=8, r=130, t=8, b=8)))
    fig.update_yaxes(gridcolor=T.grid, zeroline=False, tickfont=dict(color=T.text_2, size=11), ticksuffix="")
    fig.update_xaxes(ticks="", showgrid=False, tickfont=dict(color=T.text_2))
    return fig


def weekday_figure(table: pd.DataFrame, currency: str) -> go.Figure:
    """Spending per weekday (bars) with the average check of that day as the label."""
    if not table["count"].sum():
        return empty_figure("Немає покупок за вибраний період", height=300)
    peak = table["amount"].max()
    colors = [T.expense if a == peak else T.muted for a in table["amount"]]
    labels = [f"{percent(s)}<br>чек {money(m, currency)}" if n else "" for s, m, n in
              zip(table["share"], table["mean"], table["count"])]
    hover = [f"<b>{d}</b><br>Разом: {money(a, currency)} ({percent(s)})<br>Покупок: {n}<br>"
             f"Середній чек: {money(m, currency)}"
             for d, a, s, n, m in zip(table["day"], table["amount"], table["share"], table["count"], table["mean"])]
    fig = go.Figure(go.Bar(
        x=table["day"], y=table["amount"], marker=dict(color=colors, cornerradius=2), text=labels,
        textposition="outside", cliponaxis=False, textfont=dict(color=T.text, size=11),
        hovertext=hover, hoverinfo="text"))
    fig.update_layout(_layout_base(height=300, bargap=0.3, margin=dict(l=8, r=8, t=36, b=8)))
    fig.update_yaxes(visible=False, range=[0, peak * 1.3])
    fig.update_xaxes(ticks="", tickfont=dict(color=T.text, size=12, weight=500))
    return fig


def merchants_table(table: pd.DataFrame, currency: str, show_category: bool = True) -> html.Div:
    if table.empty:
        return html.Div("Немає покупок зі знайденим продавцем за вибраний період.", className="small text-muted")
    top = table["share"].max()
    body = [html.Tr([
        html.Td(r.merchant, className="habits-merchant", title=r.merchant),
        *([html.Td(r.category, className="text-muted text-nowrap")] if show_category else []),
        html.Td(f"{r.count}", className="text-end"),
        html.Td(money(r.mean, currency), className="text-end text-nowrap"),
        html.Td(money(r.amount, currency), className="text-end text-nowrap fw-semibold"),
        html.Td(html.Div(className="habits-share-track", children=html.Div(
            className="habits-share-bar", style={"width": f"{r.share / top * 100:.0f}%"})),
            title=percent(r.share)),
    ]) for r in table.itertuples(index=False)]
    head = html.Thead(html.Tr([html.Th("Продавець"), *([html.Th("Категорія")] if show_category else []),
                               html.Th("Покупок", className="text-end"),
                               html.Th("Сер. чек", className="text-end"), html.Th("Разом", className="text-end"),
                               html.Th("")]))
    return html.Div(html.Table([head, html.Tbody(body)], className="table table-sm habits-table mb-0"),
                    className="habits-table-wrap")


def _period_ticks(periods, start=None, end=None) -> list[str]:
    partial = h.partial_buckets(periods, start, end) if start is not None and end is not None else [False] * len(periods)
    return [h.bucket_label(p) + ("*" if part else "") for p, part in zip(periods, partial)]


def cashback_figure(cb: h.Cashback, currency: str, start=None, end=None) -> go.Figure:
    t = cb.by_period
    if t.empty or not t["amount"].sum():
        return empty_figure("Кешбеку за вибраний період немає", height=240)
    x = _period_ticks(t["period"], start, end)
    fig = go.Figure(go.Bar(
        x=x, y=t["amount"], marker=dict(color=T.income, cornerradius=2),
        text=[money(a, currency) for a in t["amount"]], textposition="outside", cliponaxis=False,
        textfont=dict(color=T.text, size=11), hovertext=[f"<b>{lab}</b><br>Нараховано: {money(a, currency)}"
                                                         for lab, a in zip(x, t["amount"])], hoverinfo="text"))
    fig.update_layout(_layout_base(height=240, bargap=0.35, margin=dict(l=8, r=8, t=20, b=8)))
    fig.update_yaxes(visible=False, range=[0, t["amount"].max() * 1.25])
    fig.update_xaxes(ticks="", tickfont=dict(color=T.text_2))
    return fig


def cashback_caption(cb: h.Cashback, currency: str) -> list:
    if not cb.accrued and not cb.withdrawals:
        return ["Немає виписок Mono за цей період або кешбеку не було."]
    parts = [html.Div([html.Strong(money(cb.accrued, currency)), " нараховано на покупки (до податку). ",
                       f"Виведено на картку: {money(cb.withdrawn, currency)} за {cb.withdrawals} раз(и) "
                       "(після податку)."])]
    if cb.in_spendee_count:
        parts.append(html.Div(f"У Spendee як дохід записано {cb.in_spendee_count} виведення на "
                              f"{money(cb.in_spendee, currency)} - вони вже в доходах, тут лише для довідки."))
    parts.append(html.Div("Кешбек не додається до доходів дашборда, тож двічі не рахується. Джерело - виписки "
                          "Mono, тому фільтри категорій і вибір вище тут не діють.", className="text-muted"))
    return parts


def _rate(value) -> str:
    """Exchange result as a share of the amount, to 0.01 %: losses are small."""
    if value is None or pd.isna(value):
        return "-"
    return f"{value * 100:+.2f}%".replace(".", ",")


def exchanges_view(table: pd.DataFrame, currency: str) -> html.Div:
    if table.empty:
        return html.Div("Обмінів валют між своїми гаманцями за вибраний період немає.", className="small text-muted")
    body = [html.Tr([
        html.Td(r.direction, className="text-nowrap"),
        html.Td(f"{r.count}", className="text-end"),
        html.Td(money(r.volume, currency), className="text-end text-nowrap"),
        html.Td(money(r.result, currency), className="text-end text-nowrap fw-semibold "
                + ("habits-loss" if r.result < 0 else "habits-gain")),
        html.Td(_rate(r.rate), className="text-end text-muted"),
    ]) for r in table.itertuples(index=False)]
    total_volume, total = table["volume"].sum(), table["result"].sum()
    body.append(html.Tr(className="habits-total", children=[
        html.Td("Разом"), html.Td(f"{table['count'].sum()}", className="text-end"),
        html.Td(money(total_volume, currency), className="text-end text-nowrap"),
        html.Td(money(total, currency), className="text-end text-nowrap fw-semibold"),
        html.Td(_rate(total / total_volume if total_volume else None), className="text-end text-muted")]))
    head = html.Thead(html.Tr([html.Th("Напрям"), html.Th("Обмінів", className="text-end"),
                               html.Th("Обміняно", className="text-end"),
                               html.Th("Проти НБУ", className="text-end"), html.Th("%", className="text-end")]))
    return html.Div(html.Table([head, html.Tbody(body)], className="table table-sm habits-table mb-0"),
                    className="habits-table-wrap")


def charity_figure(t: pd.DataFrame, currency: str, start=None, end=None) -> go.Figure:
    if t.empty or not t["amount"].sum():
        return empty_figure(f"Немає витрат у категорії {h.CHARITY} за вибраний період", height=240)
    x = _period_ticks(t["period"], start, end)
    labels = [money(a, currency, compact=True) + (f"<br>{percent(s)} доходу" if pd.notna(s) else "")
              for a, s in zip(t["amount"], t["share"])]
    fig = go.Figure(go.Bar(
        x=x, y=t["amount"], marker=dict(color=T.expense, cornerradius=2), text=labels, textposition="outside",
        cliponaxis=False, textfont=dict(color=T.text, size=11), constraintext="none",
        hovertext=[f"<b>{lab}</b><br>Пожертви: {money(a, currency)} ({n} плат.)<br>Доходи: {money(i, currency)}"
                   for lab, a, n, i in zip(x, t["amount"], t["count"], t["income"])], hoverinfo="text"))
    fig.update_layout(_layout_base(height=240, bargap=0.35, margin=dict(l=8, r=8, t=34, b=8)))
    fig.update_yaxes(visible=False, range=[0, t["amount"].max() * 1.3])
    fig.update_xaxes(ticks="", tickfont=dict(color=T.text_2))
    return fig


# ---------- KPI tiles ----------

def _tile(title: str, value: str, sub, tile_id: str) -> html.Div:
    return html.Div(className="kpi-card habits-kpi", id=tile_id, children=[
        html.Div(title, className="kpi-sub"), html.Div(value, className="kpi-value"),
        html.Div(sub, className="kpi-sub")])


def _change_text(now: float | None, before: float | None, currency: str | None) -> list:
    if now is None or before is None or not before:
        return ["За попередній період даних немає"]
    diff = now / before - 1
    shown = money(before, currency) if currency else f"{before:,.0f}".replace(",", " ")
    arrow = "▲ " if diff > 0 else "▼ " if diff < 0 else ""
    return [html.Span(arrow + percent(diff, signed=True), className="habits-delta"), f" проти {shown} раніше"]


def _signed_money(value: float, currency: str) -> str:
    return ("+" if value > 0 else "") + money(value, currency, compact=True)


def kpi_tiles(now: h.CheckStats, before: h.CheckStats | None, dec: h.Decomposition | None,
              currency: str) -> html.Div:
    b = before if before is not None and before.count else None
    tiles = [
        _tile("Середній чек", money(now.mean, currency),
              [*_change_text(now.mean, b.mean if b else None, currency), html.Br(),
               f"медіана {money(now.median, currency)}"], "habits-kpi-check"),
        _tile("Покупок", f"{now.count:,}".replace(",", " "),
              [*_change_text(float(now.count), float(b.count) if b else None, None), html.Br(),
               f"разом {money(now.amount, currency)}"], "habits-kpi-count"),
    ]
    if dec is not None and b and dec.count_effect is not None:
        tiles.append(_tile("Чому змінились витрати", _signed_money(dec.change, currency),
                           [f"більше чи менше покупок: {_signed_money(dec.count_effect, currency)}", html.Br(),
                            f"дорожчий чи дешевший чек: {_signed_money(dec.check_effect, currency)}"],
                           "habits-kpi-why"))
    else:
        tiles.append(_tile("Чому змінились витрати", "-", "За попередній період даних немає", "habits-kpi-why"))
    return html.Div(tiles, className="habits-kpis")


# ---------- captions ----------

def count_check_caption(table: pd.DataFrame, freq: str, scope: str) -> str:
    text = f"{scope}, {FREQ_TEXT[freq]}. Витрати = кількість покупок × середній чек."
    if not table.empty and table["partial"].any():
        text += " * неповний період (світліший)."
    return text


def prices_caption(table: pd.DataFrame, freq: str, scope: str) -> str:
    if len(table) < 2:
        return ""
    base = table[table["is_base"]].iloc[0]
    text = (f"{scope}, {FREQ_TEXT[freq]}. Медіанний чек як індекс: {h.bucket_label(base['period'])} = 100. "
            "Якщо в гривнях ріст більший, ніж у доларах, різниця - це здешевлення гривні, а не ціни. "
            "Перемикач UAH/USD тут не діє: показано обидві валюти.")
    if table["partial"].any():
        text += " * неповний період."
    text += " Період, у якому даних менше ніж на половину, не показано."
    if (table["count"] < 10).any():
        text += " У періодах з малою кількістю покупок (до 10) медіана ненадійна."
    return text


def weekday_caption(table: pd.DataFrame, scope: str) -> str:
    if not table["count"].sum():
        return ""
    top = table.loc[table["amount"].idxmax()]
    weekend = table.loc[table["weekday"] >= 5, "share"].sum()
    return (f"{scope}. Найбільше - {top['day']} ({percent(top['share'])}). "
            f"Вихідні (сб-нд) - {percent(weekend)} суми. День - за датою транзакції (за Києвом).")


# ---------- layout and callbacks ----------

def _card(title: str, body, hint: str = "") -> html.Div:
    return html.Div(className="habits-card", children=[
        html.Div(className="habits-card-head", children=[html.H6(title, className="mb-0"),
                                                        html.Span(hint, className="small text-muted")]),
        body,
    ])


def layout():
    return html.Div(id="habits-body", children=[
        html.H1("Звички й ціни", className="page-title mb-3"),
        html.Div(className="habits-picker", children=[
            html.Span("Що аналізуємо", className="habits-picker-label"),
            html.Div(className="habits-picker-select", children=dcc.Dropdown(
                id="habits-category", clearable=False, labels={"search": "Пошук"})),
            html.Span(id="habits-picker-note", className="small text-muted"),
        ]),
        html.Div(id="habits-kpis", className="mb-3"),
        html.Div(className="habits-row", children=[
            _card("Середній чек за категоріями",
                  dcc.Graph(id="habits-check-by-category", config=GRAPH_CONFIG),
                  "клік по категорії - аналіз нижче"),
            _card("Кількість × чек", html.Div([
                html.Div(id="habits-count-check-caption", className="small text-muted mb-1"),
                dcc.Graph(id="habits-count-check", config=GRAPH_CONFIG)])),
        ]),
        html.Div(className="habits-row", children=[
            _card("Подорожчання: гривня проти долара", html.Div([
                html.Div(id="habits-prices-caption", className="small text-muted mb-1"),
                dcc.Graph(id="habits-prices", config=GRAPH_CONFIG)])),
            _card("Дні тижня", html.Div([
                html.Div(id="habits-weekdays-caption", className="small text-muted mb-1"),
                dcc.Graph(id="habits-weekdays", config=GRAPH_CONFIG)])),
        ]),
        html.Div(className="habits-row", children=[
            _card("Топ продавців", html.Div([
                html.Div(id="habits-merchants-caption", className="small text-muted mb-1"),
                html.Div(id="habits-merchants")])),
            _card("Кешбек Mono", html.Div([
                dcc.Graph(id="habits-cashback", config=GRAPH_CONFIG),
                html.Div(id="habits-cashback-caption", className="small habits-notes")])),
        ]),
        html.Div(className="habits-row", children=[
            _card("Обмін валют проти курсу НБУ", html.Div([
                html.Div("Перекази між своїми гаманцями в різних валютах. Мінус - втрачено порівняно з "
                         "обміном за курсом НБУ на дату. Фільтр категорій тут не діє.",
                         className="small text-muted mb-1"),
                html.Div(id="habits-exchanges")])),
            _card("Благодійність", html.Div([
                html.Div(id="habits-charity-caption", className="small text-muted mb-1"),
                dcc.Graph(id="habits-charity", config=GRAPH_CONFIG)])),
        ]),
    ])


def category_options(rows: pd.DataFrame) -> list[dict]:
    cats = sorted(h.expenses(rows)["category"].dropna().unique())
    return [{"label": "Усі витрати", "value": ALL}] + [{"label": c, "value": c} for c in cats]


def pick_category(options: list[dict], current, clicked=None) -> str:
    """Clicked category wins; otherwise keep the current one if it is still there; else Food & Drink."""
    values = [o["value"] for o in options]
    for candidate in (clicked, current, DEFAULT_CATEGORY):
        if candidate and candidate in values:
            return candidate
    return ALL


def covered_period(f: Filters, first_date, last_date) -> tuple[pd.Timestamp, pd.Timestamp]:
    """The part of the selected period that the data really covers."""
    start = max(f.start, pd.Timestamp(first_date).normalize()) if first_date is not None else f.start
    end = min(f.end, pd.Timestamp(last_date).normalize()) if last_date is not None else f.end
    return start, end


def previous_rows(f: Filters, tx: pd.DataFrame, last_date) -> pd.DataFrame | None:
    """The previous period of the same length; cut to the same number of days when the current one
    is not over yet. None when the data does not reach that far back."""
    prev_start, prev_end = previous_period(f.start, f.end)
    if last_date is not None and pd.Timestamp(last_date) < f.end:
        prev_end = min(prev_end, prev_start + (pd.Timestamp(last_date).normalize() - f.start))
    first = tx["date"].min()
    if pd.isna(first) or prev_start < pd.Timestamp(first).normalize().replace(day=1):
        return None
    return filter_tx(tx, prev_start, prev_end, f.categories, f.wallets, f.exclude_one_offs)


def register(app, data):
    tx = data.transactions
    first_date = tx["date"].min()
    statements = data.mono_statements
    # Wallets that have statements (the Mono card): cashback shows only when one of them is selected.
    statement_wallets = set(tx.loc[tx["merchant"].notna(), "wallet"]) if "merchant" in tx else set()

    @app.callback(Output("habits-category", "options"), Output("habits-category", "value"),
                  Input("filters", "data"), Input("habits-check-by-category", "clickData"),
                  State("habits-category", "value"))
    def choose(store, click, current):
        if not store:
            return no_update, no_update
        options = category_options(Filters.from_store(store).rows(tx))
        clicked = click["points"][0]["customdata"] if click and ctx.triggered_id == "habits-check-by-category" else None
        return options, pick_category(options, current, clicked)

    @app.callback(Output("habits-kpis", "children"), Output("habits-check-by-category", "figure"),
                  Output("habits-count-check", "figure"), Output("habits-count-check-caption", "children"),
                  Output("habits-prices", "figure"), Output("habits-prices-caption", "children"),
                  Output("habits-weekdays", "figure"), Output("habits-weekdays-caption", "children"),
                  Output("habits-picker-note", "children"),
                  Input("filters", "data"), Input("habits-category", "value"))
    @themed
    def update(store, value):
        if not store or value is None:
            return (no_update,) * 9
        f = Filters.from_store(store)
        last = pd.Timestamp(store["last_date"]) if store.get("last_date") else None
        cur, category = f.currency, _category(value)
        scope = _scope(category)
        rows = f.rows(tx)
        prev = previous_rows(f, tx, last)
        start, end = covered_period(f, first_date, last)
        freq = h.period_freq(start, end)

        now = h.check_stats(rows, cur, category)
        before = h.check_stats(prev, cur, category) if prev is not None else None
        dec = h.decompose(rows, prev, cur, category) if prev is not None else None
        cc = h.count_x_check(rows, cur, freq, category, start, end)
        prices = h.price_index(rows, freq, category, start, end)
        week = h.by_weekday(rows, cur, category)
        note = "" if prev is None else (
            "Порівняння - з попереднім періодом такої ж довжини"
            + (" (обрізаним до тієї ж кількості днів, бо поточний ще не завершився)."
               if last is not None and last < f.end else "."))
        return (kpi_tiles(now, before, dec, cur), check_bars(h.check_by_category(rows, cur), cur, category),
                count_check_figure(cc, cur), count_check_caption(cc, freq, scope),
                prices_figure(prices), prices_caption(prices, freq, scope),
                weekday_figure(week, cur), weekday_caption(week, scope), note)

    @app.callback(Output("habits-merchants", "children"), Output("habits-merchants-caption", "children"),
                  Output("habits-cashback", "figure"), Output("habits-cashback-caption", "children"),
                  Output("habits-exchanges", "children"),
                  Output("habits-charity", "figure"), Output("habits-charity-caption", "children"),
                  Input("filters", "data"), Input("habits-category", "value"))
    @themed
    def update_more(store, value):
        if not store or value is None:
            return (no_update,) * 7
        f = Filters.from_store(store)
        last = pd.Timestamp(store["last_date"]) if store.get("last_date") else None
        cur, category = f.currency, _category(value)
        rows = f.rows(tx)
        start, end = covered_period(f, first_date, last)
        freq = h.period_freq(start, end)

        cov = h.merchant_coverage(rows, cur, category)
        merchants_caption = (f"{_scope(category)}. Продавець відомий лише для покупок карткою Mono, "
                             f"знайдених у виписці: {percent(cov)} суми." if cov is not None else "")
        if f.wallets and not set(f.wallets) & statement_wallets:
            cb = h.cashback(None, tx, start, end, freq, cur)
            cb_caption = ["Кешбек є лише в гаманці з виписками Mono, а його не вибрано у фільтрі гаманців."]
        else:
            cb = h.cashback(statements, tx, start, end, freq, cur)
            cb_caption = cashback_caption(cb, cur)
        all_cats = filter_tx(tx, f.start, f.end, None, f.wallets, f.exclude_one_offs)
        charity = h.charity_by_period(all_cats, cur, freq)
        if f.categories and h.CHARITY not in f.categories:
            charity = charity.iloc[0:0]
        charity_caption = (f"Категорія {h.CHARITY}, {FREQ_TEXT[freq]}. Частка - від усіх доходів того ж періоду "
                           "(фільтр категорій на доходи тут не діє).")
        return (merchants_table(h.top_merchants(rows, cur, category=category), cur, show_category=not category),
                merchants_caption, cashback_figure(cb, cur, start, end), cb_caption,
                exchanges_view(h.exchange_summary(data.exchanges, tx, f.start, f.end, f.wallets, cur), cur),
                charity_figure(charity, cur, start, end), charity_caption)
