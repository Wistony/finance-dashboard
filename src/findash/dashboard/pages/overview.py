"""Overview page: how am I doing overall?

KPI cards (income, expenses, net, savings rate) compared with the previous
period, income vs expenses by month, savings rate by month and the top
expense categories with their change. Every number comes from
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
from ...metrics import Totals, by_category, category_change, filter_tx, monthly, previous_period, totals

TITLE = "Огляд"

MONTHS = ["січ", "лют", "бер", "кві", "тра", "чер", "лип", "сер", "вер", "жов", "лис", "гру"]

# Colour carries identity only: income, expenses, one-off expenses, net. Green/red
# are reserved for "better/worse" in the KPI deltas.
COLORS = {"income": "#257de0", "expense": "#f47230", "one_off": "#f9b591", "net": "#1f2328",
          "rate": "#257de0", "rate_avg": "#1f2328", "grid": "#e9ebee", "text": "#59636e"}
TOP_N = 5


# ---------------------------------------------------------------- calculations

@dataclass
class Comparison:
    """The current selection and the like-for-like previous period."""
    current: Totals
    previous: Totals | None       # None when there is no data for the previous period
    prev_start: pd.Timestamp
    prev_end: pd.Timestamp
    partial_to: pd.Timestamp | None  # set when the period ends after the last date in the data
    previous_rows: pd.DataFrame | None = None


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
    return Comparison(current, totals(prev_rows, f.currency), prev_start, prev_end, partial_to, prev_rows)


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


def _style(fig: go.Figure, height: int = 360) -> go.Figure:
    fig.update_layout(
        template="plotly_white", height=height, margin={"l": 10, "r": 10, "t": 30, "b": 10},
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


# ---------------------------------------------------------------- savings rate

def savings_table(table: pd.DataFrame) -> pd.DataFrame:
    """Monthly savings rate and its 3-month average.

    The average is net / income over the 3 months, not the mean of three
    percentages, so a month with a tiny income does not swing it.
    """
    out = table[["month", "income", "net", "savings_rate"]].copy()
    income3 = out["income"].rolling(3, min_periods=3).sum()
    out["avg3"] = out["net"].rolling(3, min_periods=3).sum() / income3.where(income3 > 0)
    return out


def savings_title(st: pd.DataFrame, partial_month: pd.Timestamp | None) -> str:
    full = st if partial_month is None else st[st["month"] != partial_month]
    full = full.dropna(subset=["savings_rate"])
    if len(full) < 2:
        return "Норма заощаджень по місяцях"
    best = full.loc[full["savings_rate"].idxmax()]
    worst = full.loc[full["savings_rate"].idxmin()]
    return (f"Норма заощаджень: найвища {fmt.percent(best.savings_rate)} ({month_label(best.month)}), "
            f"найнижча {fmt.percent(worst.savings_rate)} ({month_label(worst.month)})")


def savings_figure(st: pd.DataFrame, partial_month: pd.Timestamp | None) -> go.Figure:
    fig = go.Figure()
    shown = st.dropna(subset=["savings_rate"])
    if shown.empty:
        fig.add_annotation(text="Немає доходів за вибраний період, норму заощаджень не порахувати",
                           showarrow=False, x=0.5, y=0.5, xref="paper", yref="paper",
                           font={"color": COLORS["text"]})
        fig.update_xaxes(visible=False)
        fig.update_yaxes(visible=False)
        return _style(fig, height=300)
    x = [month_label(m) for m in st["month"]]
    partial = [partial_month is not None and m == partial_month for m in st["month"]]
    pct = [fmt.percent(None if pd.isna(v) else v) for v in st["savings_rate"]]
    fig.add_scatter(name="За місяць", x=x, y=st["savings_rate"], mode="lines+markers",
                    line={"color": COLORS["rate"], "width": 2},
                    marker={"size": 8, "color": ["#ffffff" if p else COLORS["rate"] for p in partial],
                            "line": {"color": COLORS["rate"], "width": 2}},
                    customdata=[t + (" (неповний місяць)" if p else "") for t, p in zip(pct, partial)],
                    hovertemplate="%{customdata}")
    if st["avg3"].notna().any():
        fig.add_scatter(name="Середнє за 3 місяці", x=x, y=st["avg3"], mode="lines",
                        line={"color": COLORS["rate_avg"], "width": 2, "dash": "dot"},
                        customdata=[fmt.percent(None if pd.isna(v) else v) for v in st["avg3"]],
                        hovertemplate="%{customdata}")
    fig.update_layout(hovermode="x unified")
    # A month with almost no income can show -500%: keep the axis readable and say so.
    low = shown["savings_rate"].min()
    if low < -1:
        fig.update_yaxes(range=[-1.05, max(1.0, shown["savings_rate"].max()) + 0.05])
        fig.add_annotation(text="нижче -100% обрізано, точне значення - у підказці",
                           x=1, xref="paper", y=1, yref="paper", yanchor="bottom", xanchor="right",
                           showarrow=False, font={"size": 11, "color": COLORS["text"]})
    fig.update_yaxes(tickformat=".0%", zeroline=True)
    fig.update_xaxes(tickangle=0, nticks=7)
    if len(x) < 6:
        pad = (6 - len(x)) / 2
        fig.update_xaxes(range=[-0.5 - pad, len(x) - 0.5 + pad])
    return _style(fig, height=300)


# ---------------------------------------------------------------- top categories

def top_categories(rows: pd.DataFrame, previous_rows: pd.DataFrame | None, currency: str,
                   n: int = TOP_N) -> pd.DataFrame:
    """The n largest expense categories: amount, share of all expenses, change vs the previous period."""
    top = by_category(rows, currency).head(n)
    if previous_rows is None:
        return top.assign(previous=float("nan"), change=float("nan"))
    ch = category_change(rows, previous_rows, currency).set_index("category")
    return top.assign(previous=top["category"].map(ch["previous"]), change=top["category"].map(ch["change"]))


def top_categories_view(top: pd.DataFrame, currency: str, has_previous: bool) -> html.Div:
    if top.empty:
        return html.Div("Немає витрат за вибраний період.", className="overview-caption")
    biggest = top["amount"].max()
    items = []
    for r in top.itertuples():
        if not has_previous:
            delta = _delta("немає даних для порівняння")
        elif r.previous == 0:
            delta = _delta("нова в цьому періоді", None)
        else:
            delta = _money_delta(r.amount, r.previous, currency, up_is_good=False)
        items.append(html.Div(className="overview-cat", children=[
            html.Div(className="overview-cat-head", children=[
                html.Span(r.category, className="overview-cat-name"),
                html.Span([fmt.money(r.amount, currency),
                           html.Span(f" · {fmt.percent(r.share)}", className="overview-kpi-hint")],
                          className="overview-cat-value"),
            ]),
            html.Div(className="overview-cat-track", children=html.Div(
                className="overview-cat-bar", style={"width": f"{100 * r.amount / biggest:.1f}%"})),
            html.Div(delta, className="overview-cat-sub"),
        ]))
    return html.Div(items)


def top_title(top: pd.DataFrame, total_expense: float) -> str:
    if top.empty or not total_expense:
        return "Найбільші категорії витрат"
    share = top["amount"].sum() / total_expense
    return f"Топ-{len(top)} категорій - це {fmt.percent(share)} усіх витрат"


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
    st = savings_table(table)
    top = top_categories(rows, c.previous_rows, f.currency)
    return (caption, kpi_cards(c, f.currency), monthly_title(table, partial_month),
            monthly_figure(table, f.currency, partial_month, last_date),
            table_view(table, f.currency, partial_month),
            savings_title(st, partial_month), savings_figure(st, partial_month),
            top_title(top, c.current.expense),
            top_categories_view(top, f.currency, c.previous_rows is not None))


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
        html.Div(className="overview-row", children=[
            html.Div(className="overview-panel", children=[
                html.H6(id="overview-savings-title", className="overview-chart-title"),
                dcc.Loading(dcc.Graph(id="overview-savings", config={"displayModeBar": False}), type="dot"),
            ]),
            html.Div(className="overview-panel", children=[
                html.H6(id="overview-top-title", className="overview-chart-title"),
                html.Div("Зміна - до попереднього періоду, як у картках вище.",
                         className="overview-caption mb-2"),
                html.Div(id="overview-top"),
            ]),
        ]),
    ])


def register(app, data):
    tx = data.transactions

    @app.callback(Output("overview-period", "children"), Output("overview-kpis", "children"),
                  Output("overview-monthly-title", "children"), Output("overview-monthly", "figure"),
                  Output("overview-monthly-table", "children"),
                  Output("overview-savings-title", "children"), Output("overview-savings", "figure"),
                  Output("overview-top-title", "children"), Output("overview-top", "children"),
                  Input("filters", "data"))
    def update(store):
        return render(store, tx)
