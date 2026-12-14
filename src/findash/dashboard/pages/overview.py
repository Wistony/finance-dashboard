"""Overview page: how am I doing overall?

KPI cards (income, expenses, net, savings rate) compared with the previous
period, and income vs expenses by month. Every number comes from
``findash.metrics`` so it matches the other pages.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, dcc, html
from dash.exceptions import PreventUpdate

from .. import fmt
from ..filters import Filters
from ...metrics import Totals, filter_tx, monthly, previous_period, totals

TITLE = "Огляд"

MONTHS = ["січ", "лют", "бер", "кві", "тра", "чер", "лип", "сер", "вер", "жов", "лис", "гру"]

# Colour carries identity only: income, expenses, one-off expenses, net. Green/red
# are reserved for "better/worse" in the KPI deltas.
COLORS = {"income": "#257de0", "expense": "#f47230", "one_off": "#f9b591", "net": "#1f2328",
          "grid": "#e9ebee", "text": "#59636e"}


# ---------------------------------------------------------------- calculations

@dataclass
class Comparison:
    """The current selection and the like-for-like previous period."""
    current: Totals
    previous: Totals | None       # None when there is no data for the previous period
    prev_start: pd.Timestamp
    prev_end: pd.Timestamp
    partial_to: pd.Timestamp | None  # set when the period ends after the last date in the data


def compare(f: Filters, tx: pd.DataFrame, last_date: pd.Timestamp) -> Comparison:
    """Totals now vs the previous period of the same length.

    If the period is not over yet (data ends on 14.12, period ends on 31.12),
    the previous period is cut to the same number of days, so 1-14 December
    is compared with 1-14 November, not with the whole of November.
    """
    last_date = pd.Timestamp(last_date).normalize()
    current = totals(f.rows(tx), f.currency)
    prev_start, prev_end = previous_period(f.start, f.end)
    partial_to = last_date if last_date < f.end else None
    if partial_to is not None:
        prev_end = min(prev_end, prev_start + (partial_to - f.start))
    first_date = tx["date"].min()
    if pd.isna(first_date) or prev_start < pd.Timestamp(first_date).normalize().replace(day=1):
        return Comparison(current, None, prev_start, prev_end, partial_to)
    prev_rows = filter_tx(tx, prev_start, prev_end, f.categories, f.wallets, f.exclude_one_offs)
    return Comparison(current, totals(prev_rows, f.currency), prev_start, prev_end, partial_to)


def change(now: float | None, before: float | None) -> float | None:
    """Relative change, or None when it can't be computed honestly (no base or a sign flip)."""
    if now is None or before is None or before <= 0 or now < 0:
        return None
    return now / before - 1


def month_label(ts: pd.Timestamp, with_year: bool = True) -> str:
    return f"{MONTHS[ts.month - 1]} {ts.year}" if with_year else MONTHS[ts.month - 1]


def period_text(start: pd.Timestamp, end: pd.Timestamp) -> str:
    if start.year == end.year:
        return f"{start:%d.%m}-{end:%d.%m.%Y}"
    return f"{start:%d.%m.%Y}-{end:%d.%m.%Y}"


# ---------------------------------------------------------------- KPI cards

def _delta(text: str, good: bool | None = None, up: bool | None = None) -> html.Span:
    """Colour says better/worse, the arrow says the direction, so colour is never the only signal."""
    cls = {True: "overview-delta-good", False: "overview-delta-bad", None: "overview-delta-neutral"}[good]
    arrow = {True: "▲ ", False: "▼ ", None: ""}[up]
    return html.Span(arrow + text, className=f"overview-delta {cls}")


def _money_delta(now: float, before: float | None, currency: str, up_is_good: bool) -> html.Span:
    if before is None:
        return _delta("немає даних для порівняння")
    diff = now - before
    rel = change(now, before)
    if abs(diff) < 0.5:
        return _delta("без змін")
    parts = [fmt.money(diff, currency, compact=True)]
    if not parts[0].startswith("-"):
        parts[0] = "+" + parts[0]
    if rel is not None:
        parts.append(f"({fmt.percent(rel, signed=True)})")
    return _delta(" ".join(parts), (diff > 0) == up_is_good, diff > 0)


def _rate_delta(now: float | None, before: float | None) -> html.Span:
    if now is None or before is None:
        return _delta("немає даних для порівняння")
    pp = round((now - before) * 100)
    if pp == 0:
        return _delta("без змін")
    return _delta(f"{'+' if pp > 0 else ''}{pp} п.п.", pp > 0, pp > 0)


def _card(label: str, value: str, delta: html.Span, hint: str, card_id: str) -> html.Div:
    return html.Div(className="overview-kpi", id=card_id, children=[
        html.Div(label, className="overview-kpi-label"),
        html.Div(value, className="overview-kpi-value"),
        html.Div([delta, html.Span(f" {hint}", className="overview-kpi-hint")], className="overview-kpi-sub"),
    ])


def kpi_cards(c: Comparison, currency: str) -> list:
    prev = c.previous
    hint = f"до {period_text(c.prev_start, c.prev_end)}"
    cur = c.current
    cards = [
        _card("Доходи", fmt.money(cur.income, currency, compact=True),
              _money_delta(cur.income, prev.income if prev else None, currency, up_is_good=True),
              hint, "overview-kpi-income"),
        _card("Витрати", fmt.money(cur.expense, currency, compact=True),
              _money_delta(cur.expense, prev.expense if prev else None, currency, up_is_good=False),
              hint, "overview-kpi-expense"),
        _card("Нетто (доходи - витрати)", fmt.money(cur.net, currency, compact=True),
              _money_delta(cur.net, prev.net if prev else None, currency, up_is_good=True),
              hint, "overview-kpi-net"),
        _card("Норма заощаджень", fmt.percent(cur.savings_rate),
              _rate_delta(cur.savings_rate, prev.savings_rate if prev else None),
              hint, "overview-kpi-rate"),
    ]
    return cards


# ---------------------------------------------------------------- monthly chart

def monthly_table(rows: pd.DataFrame, currency: str) -> pd.DataFrame:
    """Monthly income, expenses (with the one-off part separately) and net."""
    out = monthly(rows, currency)
    if out.empty:
        return out.assign(one_off=pd.Series(dtype=float))
    one_off = monthly(rows[rows["is_one_off"]], currency)
    out["one_off"] = (out["month"].map(dict(zip(one_off["month"], one_off["expense"])))
                      .fillna(0.0) if not one_off.empty else 0.0)
    return out


def monthly_title(table: pd.DataFrame, partial_month: pd.Timestamp | None) -> str:
    """The chart title states the finding, not the content."""
    full = table if partial_month is None else table[table["month"] != partial_month]
    if full.empty:
        return "Доходи і витрати по місяцях"
    negative = int((full["net"] < 0).sum())
    n = len(full)
    if negative == 0:
        return f"Доходи перевищували витрати в усіх {n} повних місяцях" if n > 1 else \
            "Доходи перевищили витрати"
    if negative == n:
        return "Витрати перевищували доходи в кожному повному місяці" if n > 1 else \
            "Витрати перевищили доходи"
    return f"Витрати перевищили доходи в {negative} з {n} повних місяців"


def monthly_figure(table: pd.DataFrame, currency: str, partial_month: pd.Timestamp | None,
                   last_date: pd.Timestamp) -> go.Figure:
    fig = go.Figure()
    if table.empty:
        fig.add_annotation(text="Немає доходів і витрат за вибраний період", showarrow=False,
                           x=0.5, y=0.5, xref="paper", yref="paper", font={"color": COLORS["text"]})
        fig.update_xaxes(visible=False)
        fig.update_yaxes(visible=False)
        return _style(fig)

    x = [month_label(m) for m in table["month"]]
    is_partial = [partial_month is not None and m == partial_month for m in table["month"]]
    pattern = {"shape": ["/" if p else "" for p in is_partial], "fgcolor": "#ffffff", "solidity": 0.25}
    sym = fmt.currency_label(currency)

    def custom(values):
        return [fmt.money(v, currency) for v in values]

    fig.add_bar(name="Доходи", x=x, y=table["income"], offsetgroup="income",
                marker={"color": COLORS["income"], "pattern": pattern},
                customdata=custom(table["income"]), hovertemplate="%{customdata}")
    regular = table["expense"] - table["one_off"]
    fig.add_bar(name="Витрати", x=x, y=regular, offsetgroup="expense",
                marker={"color": COLORS["expense"], "pattern": pattern},
                customdata=custom(regular), hovertemplate="%{customdata}")
    if (table["one_off"] > 0).any():
        fig.add_bar(name="з них разові", x=x, y=table["one_off"], base=regular, offsetgroup="expense",
                    marker={"color": COLORS["one_off"], "pattern": pattern},
                    customdata=custom(table["one_off"]), hovertemplate="%{customdata}")
    fig.add_scatter(name="Нетто", x=x, y=table["net"], mode="lines+markers",
                    line={"color": COLORS["net"], "width": 2}, marker={"size": 8, "line": {"color": "#fff", "width": 2}},
                    customdata=custom(table["net"]), hovertemplate="%{customdata}")
    if any(is_partial):
        fig.add_annotation(x=x[-1], y=1, yref="paper", yanchor="bottom", showarrow=False,
                           text=f"по {pd.Timestamp(last_date):%d.%m}", font={"size": 11, "color": COLORS["text"]})
    fig.update_layout(barmode="group", bargap=0.25, bargroupgap=0.06, hovermode="x unified")
    if len(x) < 6:  # keep bars narrow when only a few months are selected
        pad = (6 - len(x)) / 2
        fig.update_xaxes(range=[-0.5 - pad, len(x) - 0.5 + pad])
    fig.update_yaxes(title=None, ticksuffix="" if currency == "usd" else f" {sym}",
                     tickprefix="$" if currency == "usd" else "", tickformat=",.0f")
    return _style(fig)


def _style(fig: go.Figure) -> go.Figure:
    fig.update_layout(
        template="plotly_white", height=360, margin={"l": 10, "r": 10, "t": 30, "b": 10},
        font={"family": "system-ui, -apple-system, 'Segoe UI', sans-serif", "size": 12, "color": "#1f2328"},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
        separators=", ", plot_bgcolor="#ffffff", paper_bgcolor="#ffffff",
    )
    fig.update_xaxes(showgrid=False, linecolor=COLORS["grid"], tickfont={"color": COLORS["text"]})
    fig.update_yaxes(gridcolor=COLORS["grid"], zerolinecolor="#c9ced4", tickfont={"color": COLORS["text"]})
    return fig


def table_view(table: pd.DataFrame, currency: str, partial_month: pd.Timestamp | None) -> html.Table:
    head = html.Thead(html.Tr([html.Th("Місяць"), html.Th("Доходи"), html.Th("Витрати"),
                               html.Th("з них разові"), html.Th("Нетто"), html.Th("Норма")]))
    body = html.Tbody([
        html.Tr([
            html.Td(month_label(r.month) + (" (неповний)" if r.month == partial_month else "")),
            html.Td(fmt.money(r.income, currency)), html.Td(fmt.money(r.expense, currency)),
            html.Td(fmt.money(r.one_off, currency) if r.one_off else "-"),
            html.Td(fmt.money(r.net, currency)),
            html.Td(fmt.percent(None if pd.isna(r.savings_rate) else r.savings_rate)),
        ]) for r in table.itertuples()
    ])
    return html.Table([head, body], className="table table-sm overview-table")


# ---------------------------------------------------------------- page

def render(store: dict | None, tx: pd.DataFrame):
    """Everything the page shows for one state of the global filters."""
    if not store:
        raise PreventUpdate
    f = Filters.from_store(store)
    last_date = pd.Timestamp(store.get("last_date") or tx["date"].max()).normalize()
    c = compare(f, tx, last_date)
    rows = f.rows(tx)
    table = monthly_table(rows, f.currency)
    partial_month = last_date.replace(day=1) if c.partial_to is not None else None
    if partial_month is not None and not (table["month"] == partial_month).any():
        partial_month = None
    shown_end = min(f.end, last_date)
    caption = f"Період: {f.start:%d.%m.%Y} - {shown_end:%d.%m.%Y}"
    if c.partial_to is not None:
        caption += f" (дані є по {last_date:%d.%m.%Y}, порівняння з тією ж кількістю днів)"
    return (caption, kpi_cards(c, f.currency), monthly_title(table, partial_month),
            monthly_figure(table, f.currency, partial_month, last_date),
            table_view(table, f.currency, partial_month))


def layout():
    return html.Div(id="overview-body", children=[
        html.H4("Огляд", className="mb-0"),
        html.Div(id="overview-period", className="overview-caption mb-3"),
        html.Div(id="overview-kpis", className="overview-kpis mb-4"),
        html.Div(className="overview-panel", children=[
            html.H6(id="overview-monthly-title", className="overview-chart-title"),
            dcc.Loading(dcc.Graph(id="overview-monthly", config={"displayModeBar": False}), type="dot"),
            html.Details(className="overview-details", children=[
                html.Summary("Показати таблицю"),
                html.Div(id="overview-monthly-table"),
            ]),
        ]),
    ])


def register(app, data):
    tx = data.transactions

    @app.callback(Output("overview-period", "children"), Output("overview-kpis", "children"),
                  Output("overview-monthly-title", "children"), Output("overview-monthly", "figure"),
                  Output("overview-monthly-table", "children"),
                  Input("filters", "data"))
    def update(store):
        return render(store, tx)
