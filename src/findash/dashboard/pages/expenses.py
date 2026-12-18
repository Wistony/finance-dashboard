"""Expenses page: where the money goes, how categories change, drill-down to transactions.

Blocks, top to bottom:
- KPI tiles: expenses for the period vs the previous one, average per month, largest category.
- Expenses by category (bars) and the change against the previous period (diverging bars).
- Top 10 single expenses (whole selection, or one category once it is picked in the drill-down).
- Category x month heat map.
- Drill-down: monthly expenses of one category and its transactions. Opened by a click on a bar
  or a heat-map cell, or chosen in the dropdown. A transaction with a Silpo receipt or a receipt from
  the e-mails can be unfolded to its products; tickets bought by e-mail show the event.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, State, ctx, dcc, html, no_update
from plotly.subplots import make_subplots

from ... import gmail as G
from ... import silpo as S
from ...metrics import by_category, category_change, category_month, totals
from ...metrics import full_months as _full_months
from .. import cache
from ..components import GAP, bar_label_font, card, empty_figure, graph, kpi_tile, layout_base
from ..filters import Filters, _segmented, period_months
from ..fmt import kpi_money, money, month_label, percent
from ..theme import T, money_axis, themed

TITLE = "Витрати"

# Colors come from the active theme (T): expense hue for magnitude, less <-> more for the change.
TOP_CHANGES = 10
TOP_EXPENSES = 10
MAX_TABLE_ROWS = 200


def _category_axis(fig: go.Figure, **kw) -> None:
    """Category labels left of horizontal bars: a clear gap from the bars and medium weight."""
    fig.update_yaxes(
        automargin=True,
        ticks="",
        ticklabelstandoff=10,
        tickfont=dict(color=T.text, size=12, weight=500),
        **kw,
    )


def months_in_period(f: Filters, last_date: pd.Timestamp | None) -> int:
    """Calendar months from the start to the end of the period, not counting months after the data ends."""
    return len(period_months(f, last_date))


# ---------- figures (pure functions, tested on synthetic data) ----------


def category_bars(cats: pd.DataFrame, currency: str, selected: str | None = None) -> go.Figure:
    if cats.empty:
        return empty_figure("Немає витрат за вибраний період")
    cats = cats.iloc[::-1]  # largest on top
    colors = [T.expense if not selected or c == selected else T.muted for c in cats["category"]]
    labels = [
        f"{GAP}{money(a, currency, compact=True)} · {percent(s)}"
        for a, s in zip(cats["amount"], cats["share"])
    ]
    hover = [
        f"<b>{c}</b><br>{money(a, currency)} · {percent(s)} витрат<br>Транзакцій: {n}"
        for c, a, s, n in zip(cats["category"], cats["amount"], cats["share"], cats["transactions"])
    ]
    fig = go.Figure(
        go.Bar(
            x=cats["amount"],
            y=cats["category"],
            orientation="h",
            marker=dict(color=colors, cornerradius=2),
            text=labels,
            textposition="outside",
            cliponaxis=False,
            textfont=bar_label_font(),
            customdata=cats["category"],
            hovertext=hover,
            hoverinfo="text",
        )
    )
    fig.update_layout(
        layout_base(
            height=max(220, 26 * len(cats) + 20), bargap=0.4, margin=dict(l=8, r=140, t=4, b=4)
        )
    )
    fig.update_xaxes(visible=False, range=[0, cats["amount"].max() * 1.02])
    _category_axis(fig)
    return fig


# Share of the largest change kept free for a bar label beyond the bar's end.
LABEL_ROOM = 0.7


def change_bars(change: pd.DataFrame, currency: str, top: int = TOP_CHANGES) -> go.Figure:
    change = change[change["change"].round(2) != 0].head(top)
    if change.empty:
        return empty_figure("Без змін проти попереднього періоду")
    change = change.iloc[::-1]
    colors = [T.more if v > 0 else T.less for v in change["change"]]
    labels = [("+" if v > 0 else "") + money(v, currency, compact=True) for v in change["change"]]
    bar_text = [GAP + t if v > 0 else t + GAP for t, v in zip(labels, change["change"])]
    hover = [
        f"<b>{c}</b><br>Зараз: {money(cur, currency)}<br>Раніше: {money(prev, currency)}<br>"
        f"Різниця: {lab}"
        for c, cur, prev, lab in zip(
            change["category"], change["current"], change["previous"], labels
        )
    ]
    span = change["change"].abs().max()
    # Room for the outside labels on each side that has bars, so a long bar's label
    # doesn't run into the category names (left) or the card edge (right).
    room = span * LABEL_ROOM
    left = change["change"].min()
    right = change["change"].max()
    x_range = [
        left - room if left < 0 else -span * 0.05,
        right + room if right > 0 else span * 0.05,
    ]
    fig = go.Figure(
        go.Bar(
            x=change["change"],
            y=change["category"],
            orientation="h",
            marker=dict(color=colors, cornerradius=2),
            text=bar_text,
            textposition="outside",
            cliponaxis=False,
            textfont=bar_label_font(),
            customdata=change["category"],
            hovertext=hover,
            hoverinfo="text",
        )
    )
    fig.update_layout(
        layout_base(
            height=max(220, 26 * len(change) + 40), bargap=0.4, margin=dict(l=8, r=70, t=4, b=4)
        )
    )
    fig.update_xaxes(
        range=x_range,
        zeroline=True,
        zerolinecolor=T.axis,
        zerolinewidth=1,
        showgrid=False,
        showticklabels=False,
    )
    _category_axis(fig)
    return fig


def full_months(f: Filters, last_date: pd.Timestamp | None) -> list[pd.Timestamp]:
    """Months wholly inside the period and the data (no cut first month, no unfinished last one)."""
    return _full_months(f.start, f.end, f.first_date, last_date)


def category_average(matrix: pd.DataFrame, months: list[pd.Timestamp]) -> pd.Series:
    """Average expense per category over the given months; a month with no spending counts as 0."""
    if matrix.empty or not months:
        return pd.Series(dtype=float)
    return matrix.reindex(columns=months, fill_value=0.0).sum(axis=1) / len(months)


def heatmap(
    matrix: pd.DataFrame,
    currency: str,
    partial_month: pd.Timestamp | None = None,
    average: pd.Series | None = None,
) -> go.Figure:
    """Category x month heat map. ``average`` adds a separate "Середнє" column on the right in a neutral
    fill, outside the colour scale, so it doesn't change the colours of the months."""
    if matrix.empty:
        return empty_figure("Немає витрат за вибраний період")
    months = list(matrix.columns)
    x = [
        month_label(m) + ("*" if partial_month is not None and m == partial_month else "")
        for m in months
    ]
    cats = list(matrix.index)
    z = matrix.values
    hover = [
        [f"<b>{c}</b><br>{month_label(m)}: {money(v, currency)}" for m, v in zip(months, row)]
        for c, row in zip(cats, z)
    ]
    show_text = len(months) <= 12
    short = lambda v: money(v, currency, compact=True).replace("\u00a0грн", "") if v else ""  # noqa: E731
    text = [[short(v) for v in row] for row in z]
    with_avg = average is not None and not average.empty
    if with_avg:
        fig = make_subplots(
            rows=1,
            cols=2,
            shared_yaxes=True,
            horizontal_spacing=0.012,
            column_widths=[len(months), max(1.2, len(months) * 0.1)],
        )
    else:
        fig = go.Figure()
    fig.add_trace(
        go.Heatmap(
            z=z,
            x=x,
            y=cats,
            customdata=[[m.isoformat() for m in months]] * len(cats),
            colorscale=[[i / (len(T.sequential()) - 1), c] for i, c in enumerate(T.sequential())],
            hovertext=hover,
            hoverinfo="text",
            xgap=2,
            ygap=2,
            showscale=False,
            text=text if show_text else None,
            texttemplate="%{text}" if show_text else None,
            textfont=dict(size=11),
        ),
        **({"row": 1, "col": 1} if with_avg else {}),
    )
    if with_avg:
        avg = average.reindex(cats).fillna(0.0)
        fig.add_trace(
            go.Heatmap(
                z=[[0.0] for _ in cats],
                x=["Середнє"],
                y=cats,
                customdata=[[""] for _ in cats],
                colorscale=[[0, T.surface_2], [1, T.surface_2]],
                showscale=False,
                xgap=2,
                ygap=2,
                text=[[short(v) or "0"] for v in avg],
                texttemplate="%{text}",
                textfont=dict(size=11, color=T.text, weight=600),
                hovertext=[
                    [f"<b>{c}</b><br>У середньому за місяць: {money(v, currency)}"]
                    for c, v in zip(cats, avg)
                ],
                hoverinfo="text",
            ),
            row=1,
            col=2,
        )
        fig.update_xaxes(
            side="top", ticks="", tickfont=dict(color=T.text, weight=600), row=1, col=2
        )
    fig.update_layout(
        layout_base(height=max(240, 24 * len(cats) + 60), margin=dict(l=8, r=8, t=4, b=8))
    )
    fig.update_yaxes(autorange="reversed", automargin=True, ticks="")
    fig.update_xaxes(
        side="top",
        ticks="",
        tickangle=0 if len(months) <= 18 else -45,
        automargin=True,
        **({"row": 1, "col": 1} if with_avg else {}),
    )
    return fig


def category_months(
    rows: pd.DataFrame,
    category: str,
    currency: str,
    months: list[pd.Timestamp],
    selected_month: pd.Timestamp | None = None,
) -> go.Figure:
    sel = rows[(rows["kind"] == "expense") & (rows["category"] == category)]
    if sel.empty or not months:
        return empty_figure("Немає витрат у цій категорії за період")
    series = sel.groupby("month")[f"amount_{currency}"].sum().abs().reindex(months, fill_value=0.0)
    colors = [
        T.expense if selected_month is None or m == selected_month else T.muted
        for m in series.index
    ]
    fig = go.Figure(
        go.Bar(
            x=[month_label(m) for m in series.index],
            y=series.values,
            marker=dict(color=colors, cornerradius=2),
            customdata=[m.isoformat() for m in series.index],
            hovertext=[f"{month_label(m)}: {money(v, currency)}" for m, v in series.items()],
            hoverinfo="text",
        )
    )
    avg = series.mean()
    fig.add_hline(
        y=avg,
        line=dict(color=T.text_2, width=1, dash="dot"),
        annotation_text=f"в середньому {money(avg, currency, compact=True)}",
        annotation_position="top right",
        annotation_font=dict(size=11, color=T.text_2),
    )
    fig.update_layout(layout_base(height=220, bargap=0.3, margin=dict(l=8, r=8, t=8, b=8)))
    fig.update_yaxes(gridcolor=T.grid, zeroline=False, tickfont=dict(color=T.text_2, size=11))
    money_axis(fig, 0.0, float(series.max()), currency)
    fig.update_xaxes(ticks="", tickangle=0 if len(months) <= 18 else -45)
    return fig


def _short(text, limit: int = 38) -> str:
    text = text.strip() if isinstance(text, str) else ""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def top_expenses(rows: pd.DataFrame, currency: str, n: int = TOP_EXPENSES) -> pd.DataFrame:
    """The n largest single expenses, largest first, with a positive ``amount_abs``."""
    sel = rows[rows["kind"] == "expense"]
    sel = sel.assign(amount_abs=sel[f"amount_{currency}"].abs())
    return sel.sort_values(["amount_abs", "date"], ascending=[False, False]).head(n)


def top_expenses_bars(top: pd.DataFrame, currency: str) -> go.Figure:
    """One bar per transaction. Bars are placed by rank, so two equal labels never merge."""
    if top.empty:
        return empty_figure("Немає витрат за вибраний період")
    top = top.iloc[::-1]  # largest on top
    ranks = list(range(len(top)))
    ticks = [f"{d:%d.%m.%Y} · {c}" for d, c in zip(top["date"], top["category"])]
    one_off = (
        top["is_one_off"].fillna(False).astype(bool).tolist()
        if "is_one_off" in top
        else [False] * len(top)
    )
    colors = [T.one_off if o else T.expense for o in one_off]
    labels = [
        GAP
        + money(a, currency)
        + (f" · {_short(n)}" if _short(n) else "")
        + (" · разова" if o else "")
        for a, n, o in zip(top["amount_abs"], top["note"], one_off)
    ]
    hover = []
    for r, o in zip(top.itertuples(index=False), one_off):
        lines = [
            f"<b>{money(r.amount_abs, currency)}</b>",
            f"{r.date:%d.%m.%Y} · {r.category} · {r.wallet}",
        ]
        if r.currency.lower() != currency:
            lines.append(f"Оригінал: {original_amount(abs(r.amount), r.currency)}")
        if _short(r.note, 80):
            lines.append(_short(r.note, 80))
        if o:
            lines.append("Разова витрата")
        hover.append("<br>".join(lines))
    fig = go.Figure(
        go.Bar(
            x=top["amount_abs"],
            y=ranks,
            orientation="h",
            marker=dict(color=colors, cornerradius=2),
            text=labels,
            textposition="outside",
            cliponaxis=False,
            textfont=bar_label_font(),
            hovertext=hover,
            hoverinfo="text",
        )
    )
    fig.update_layout(
        layout_base(
            height=max(100, 30 * len(top) + 20), bargap=0.35, margin=dict(l=8, r=8, t=4, b=4)
        )
    )
    fig.update_xaxes(visible=False, range=[0, top["amount_abs"].max() * 1.9])
    _category_axis(fig, tickmode="array", tickvals=ranks, ticktext=ticks)
    return fig


def original_amount(value: float, code: str) -> str:
    """The amount in the wallet's own currency, e.g. "€12" or "$5"."""
    if code in ("UAH", "USD"):
        return money(value, code.lower())
    return f"{value:,.0f}".replace(",", "\u00a0") + f"\u00a0{code}"


def receipt_details(items: pd.DataFrame) -> html.Details:
    """A folded list of a Silpo receipt's products under the transaction's note."""
    lines = [
        html.Li(f"{r.name} · {str(r.quantity).removesuffix('.0')} × {money(r.price_uah, 'uah')}")
        for r in items.itertuples(index=False)
    ]
    return html.Details(
        [html.Summary(f"чек Сільпо · {len(lines)} позицій"), html.Ul(lines)],
        className="silpo-receipt",
    )


def letter_details(info: dict) -> list:
    """What the e-mails say about a transaction: the event of the tickets, the receipt's products."""
    out = []
    event = info.get("event")
    if event is not None:
        when = f", {event.event_time:%d.%m.%Y}" if pd.notna(event.event_time) else ""
        place = f", {event.city}" if event.city else ""
        out.append(html.Div(f"квитки: {event.title}{place}{when}", className="letter-event"))
    receipt = info.get("receipt")
    if receipt is not None:
        seller, items = receipt
        lines = [
            html.Li(f"{r.name} · {r.quantity:g} × {money(r.price_uah, 'uah')}")
            for r in items.itertuples(index=False)
        ]
        out.append(
            html.Details(
                [html.Summary(f"чек з пошти · {len(lines)} позицій"), html.Ul(lines)],
                className="silpo-receipt",
            )
        )
    return out


def transactions_table(
    rows: pd.DataFrame,
    currency: str,
    sort: str = "date",
    receipts: dict[str, pd.DataFrame] | None = None,
    letters: dict[str, dict] | None = None,
) -> html.Div:
    if rows.empty:
        return html.Div("Немає транзакцій.", className="text-muted small")
    col = f"amount_{currency}"
    rows = rows.assign(abs_amount=rows[col].abs())
    rows = rows.sort_values("abs_amount" if sort == "amount" else "date", ascending=False)
    shown = rows.head(MAX_TABLE_ROWS)
    body = []
    for r in shown.itertuples(index=False):
        original = (
            "" if r.currency.lower() == currency else original_amount(abs(r.amount), r.currency)
        )
        body.append(
            html.Tr(
                [
                    html.Td(f"{r.date:%d.%m.%Y}", className="text-nowrap"),
                    html.Td(r.category),
                    html.Td(r.wallet),
                    html.Td(
                        [
                            r.note if isinstance(r.note, str) else "",
                            receipt_details(receipts[r.id])
                            if receipts and r.id in receipts
                            else None,
                            *(letter_details(letters[r.id]) if letters and r.id in letters else []),
                        ]
                    ),
                    html.Td(
                        r.labels_raw if isinstance(r.labels_raw, str) else "",
                        className="text-muted",
                    ),
                    html.Td(original, className="text-end text-muted text-nowrap"),
                    html.Td(
                        money(r.abs_amount, currency), className="text-end text-nowrap fw-semibold"
                    ),
                ]
            )
        )
    head = html.Thead(
        html.Tr(
            [
                html.Th("Дата"),
                html.Th("Категорія"),
                html.Th("Гаманець"),
                html.Th("Нотатка"),
                html.Th("Теги"),
                html.Th("Оригінал", className="text-end"),
                html.Th("Сума", className="text-end"),
            ]
        )
    )
    note = (
        f"Показано {len(shown)} з {len(rows)} транзакцій."
        if len(rows) > len(shown)
        else f"Транзакцій: {len(rows)}, разом {money(rows['abs_amount'].sum(), currency)}."
    )
    return html.Div(
        [
            html.Div(note, className="small text-muted mb-1"),
            html.Div(
                dbc.Table(
                    [head, html.Tbody(body)], size="sm", hover=True, className="expenses-table mb-0"
                ),
                className="expenses-table-wrap",
            ),
        ]
    )


# ---------- KPI tiles ----------


def comparison_text(f: Filters) -> str:
    """Which two periods are compared, e.g. "01.01-14.12.2026 з 01.01-14.12.2025"."""
    p_start, p_end = f.previous_period()
    return f"{f.start:%d.%m.%Y} - {f.shown_end():%d.%m.%Y} з {p_start:%d.%m.%Y} - {p_end:%d.%m.%Y}"


def kpi_tiles(
    rows: pd.DataFrame, prev: pd.DataFrame | None, f: Filters, last_date: pd.Timestamp | None
) -> dbc.Row:
    cur = f.currency
    now = totals(rows, cur).expense
    before = totals(prev, cur).expense if prev is not None else 0.0
    if before:
        diff = (now - before) / before
        word = "більше" if diff > 0 else "менше"
        p_start, p_end = f.previous_period()
        cmp = html.Span(
            [
                html.Span(
                    "▲ " if diff > 0 else "▼ ",
                    className="expenses-up" if diff > 0 else "expenses-down",
                ),
                f"на {percent(abs(diff))} {word}, ніж за {p_start:%d.%m.%Y} - {p_end:%d.%m.%Y} "
                f"({money(before, cur)})",
            ]
        )
    else:
        cmp = "За попередній період даних немає"
    months = full_months(f, last_date)
    if months:
        in_full = rows[(rows["kind"] == "expense") & rows["month"].isin(months)]
        avg = totals(in_full, cur).expense / len(months)
        avg_sub = f"за {len(months)} повн. міс."
        if len(months) < len(period_months(f, last_date)):
            avg_sub += " (неповні місяці не враховано)"
    else:
        avg, avg_sub = None, "немає повних місяців"
    cats = by_category(rows, cur)
    if cats.empty:
        top_value, top_sub = "-", "Немає витрат"
    else:
        top = cats.iloc[0]
        top_value, top_sub = (
            top["category"],
            f"{money(top['amount'], cur)} · {percent(top['share'])} витрат",
        )
    return dbc.Row(
        className="g-3 mb-3",
        children=[
            kpi_tile("Витрати за період", kpi_money(now, cur), cmp, "expenses-kpi-total"),
            kpi_tile("В середньому на місяць", kpi_money(avg, cur), avg_sub, "expenses-kpi-avg"),
            kpi_tile("Найбільша категорія", top_value, top_sub, "expenses-kpi-top"),
        ],
    )


# ---------- layout and callbacks ----------


def layout():
    return html.Div(
        id="expenses-body",
        children=[
            html.H1("Витрати", className="page-title mb-3"),
            html.Div(id="expenses-kpis"),
            dbc.Row(
                className="g-3 mb-3",
                children=[
                    dbc.Col(
                        lg=6,
                        children=card(
                            "expenses",
                            "Витрати за категоріями",
                            "клік по категорії - деталізація",
                            graph("expenses-by-category", 410),
                        ),
                    ),
                    dbc.Col(
                        lg=6,
                        children=card(
                            "expenses",
                            "Зміна проти попереднього періоду",
                            "",
                            html.Div(
                                [
                                    html.Div(
                                        id="expenses-change-caption",
                                        className="small text-muted mb-1",
                                    ),
                                    graph("expenses-change", 300),
                                ]
                            ),
                        ),
                    ),
                ],
            ),
            html.Div(
                className="mb-3",
                children=card(
                    "expenses",
                    f"Топ-{TOP_EXPENSES} витрат",
                    "найбільші окремі транзакції",
                    html.Div(
                        [
                            html.Div(id="expenses-top-caption", className="small text-muted mb-1"),
                            graph("expenses-top", 320),
                        ]
                    ),
                ),
            ),
            html.Div(
                className="mb-3",
                children=card(
                    "expenses",
                    "Категорії по місяцях",
                    "клік по клітинці - транзакції цього місяця",
                    html.Div(
                        [
                            graph("expenses-heatmap", 420),
                            html.Div(id="expenses-heatmap-note", className="small text-muted"),
                        ]
                    ),
                ),
            ),
            card(
                "expenses",
                "Деталізація",
                "",
                html.Div(
                    [
                        # One row on one baseline, styled like the global filter bar.
                        html.Div(
                            className="drill-bar",
                            children=[
                                html.Div(
                                    className="drill-category",
                                    children=dcc.Dropdown(
                                        id="expenses-drill-category",
                                        placeholder="Вибери категорію",
                                        labels={"search": "Пошук"},
                                    ),
                                ),
                                html.Div(id="expenses-drill-month-label", className="drill-scope"),
                                dbc.Button(
                                    "Показати весь період",
                                    id="expenses-drill-reset",
                                    className="drill-reset d-none",
                                    color="link",
                                    size="sm",
                                ),
                                html.Div(className="filter-spacer"),
                                html.Span("Сортування", className="drill-sort-label"),
                                _segmented(
                                    "expenses-sort",
                                    [
                                        {"label": "За датою", "value": "date"},
                                        {"label": "За сумою", "value": "amount"},
                                    ],
                                    "date",
                                ),
                            ],
                        ),
                        graph("expenses-drill-chart", 80),
                        html.Div(id="expenses-drill-table"),
                    ]
                ),
            ),
            dcc.Store(id="expenses-drill-month"),
        ],
    )


def register(app, data):
    receipts = S.items_by_transaction(data.silpo)
    letters = G.details_by_transaction(data.gmail)
    tx = data.transactions

    @app.callback(
        Output("expenses-kpis", "children"),
        Output("expenses-by-category", "figure"),
        Output("expenses-change", "figure"),
        Output("expenses-change-caption", "children"),
        Output("expenses-heatmap", "figure"),
        Output("expenses-heatmap-note", "children"),
        Output("expenses-drill-category", "options"),
        Input("filters", "data"),
        Input("expenses-drill-category", "value"),
    )
    @cache.memo
    @themed
    def update_overview(store, selected):
        if not store:
            return (no_update,) * 7
        f = Filters.from_store(store)
        last = f.last_date
        rows, prev = f.rows(tx), f.previous_rows(tx)
        cats = by_category(rows, f.currency)
        if prev is None or prev[prev["kind"] == "expense"].empty:
            change_fig, caption = empty_figure("За попередній період даних немає"), ""
        else:
            change_fig = change_bars(category_change(rows, prev, f.currency), f.currency)
            same_days = (
                " Поточний період ще триває, тому попередній узято по той самий день."
                if f.last_date is not None and f.last_date < f.end
                else ""
            )
            caption = (
                f"Порівняння: {comparison_text(f)}.{same_days} "
                f"Праворуч - витратили більше, ліворуч - менше. Топ-{TOP_CHANGES} за розміром зміни."
            )
        matrix = category_month(rows, f.currency)
        partial = f.partial_month()
        notes = []
        if partial is not None and not matrix.empty and partial in matrix.columns:
            notes.append(f"* неповний місяць: дані до {last:%d.%m.%Y}.")
        avg_months = full_months(f, last)
        if avg_months:
            notes.append(
                f"Середнє - за {len(avg_months)} повних міс."
                + (" без неповного місяця" if partial is not None else "")
                + "; місяць без витрат у категорії рахується як 0."
            )
        return (
            kpi_tiles(rows, prev, f, last),
            category_bars(cats, f.currency, selected),
            change_fig,
            caption,
            heatmap(matrix, f.currency, partial, category_average(matrix, avg_months)),
            " ".join(notes),
            list(cats["category"]),
        )

    @app.callback(
        Output("expenses-top", "figure"),
        Output("expenses-top-caption", "children"),
        Input("filters", "data"),
        Input("expenses-drill-category", "value"),
    )
    @cache.memo
    @themed
    def update_top(store, category):
        if not store:
            return no_update, no_update
        f = Filters.from_store(store)
        rows = f.rows(tx)
        if category:
            rows = rows[rows["category"] == category]
            scope = [
                "У категорії ",
                html.Strong(category),
                " (вибрана в деталізації; очисти вибір там, щоб побачити всі категорії).",
            ]
        elif f.categories:
            scope = ["У категоріях, вибраних у фільтрі."]
        else:
            scope = ["Усі категорії."]
        if f.labels:
            scope.append(" Лише транзакції з тегами, вибраними у фільтрі.")
        if not f.exclude_one_offs:
            scope.append(" Разові витрати світліші.")
        return top_expenses_bars(top_expenses(rows, f.currency), f.currency), scope

    @app.callback(
        Output("expenses-drill-category", "value"),
        Output("expenses-drill-month", "data"),
        Input("expenses-by-category", "clickData"),
        Input("expenses-change", "clickData"),
        Input("expenses-heatmap", "clickData"),
        Input("expenses-drill-chart", "clickData"),
        Input("expenses-drill-reset", "n_clicks"),
        Input("expenses-drill-category", "value"),
        State("expenses-drill-month", "data"),
        prevent_initial_call=True,
    )
    def select(bar_click, change_click, heat_click, drill_click, _reset, category, month):
        trigger = ctx.triggered_id
        if trigger in ("expenses-by-category", "expenses-change") and (bar_click or change_click):
            point = (bar_click if trigger == "expenses-by-category" else change_click)["points"][0]
            return point["customdata"], None
        if trigger == "expenses-heatmap" and heat_click:
            point = heat_click["points"][0]
            return point["y"], point.get(
                "customdata"
            ) or None  # the average column opens the whole period
        if trigger == "expenses-drill-chart" and drill_click:
            return no_update, drill_click["points"][0]["customdata"]
        if trigger == "expenses-drill-reset":
            return no_update, None
        if trigger == "expenses-drill-category":
            return no_update, None
        return no_update, month

    @app.callback(
        Output("expenses-drill-chart", "figure"),
        Output("expenses-drill-table", "children"),
        Output("expenses-drill-month-label", "children"),
        Output("expenses-drill-reset", "className"),
        Input("filters", "data"),
        Input("expenses-drill-category", "value"),
        Input("expenses-drill-month", "data"),
        Input("expenses-sort", "value"),
    )
    @cache.memo
    @themed
    def update_drill(store, category, month, sort):
        hidden = "drill-reset d-none"
        if not store:
            return no_update, no_update, no_update, no_update
        f = Filters.from_store(store)
        if not category:
            return (
                empty_figure("Вибери категорію в списку або клікни по графіку вище", height=80),
                html.Div(),
                "",
                hidden,
            )
        rows = f.rows(tx)
        rows = rows[(rows["kind"] == "expense") & (rows["category"] == category)]
        month_ts = pd.Timestamp(month) if month else None
        fig = category_months(rows, category, f.currency, period_months(f, f.last_date), month_ts)
        if month_ts is not None:
            rows = rows[rows["month"] == month_ts]
            label = html.Span(["Місяць: ", html.Strong(month_label(month_ts))])
            reset = "drill-reset"
        else:
            label = html.Span(
                "Увесь вибраний період · клік по стовпчику - один місяць", className="text-muted"
            )
            reset = hidden
        return fig, transactions_table(rows, f.currency, sort, receipts, letters), label, reset
