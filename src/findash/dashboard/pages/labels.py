"""Labels page: trips, events, subscriptions and how much of the spending has labels at all.

Blocks, top to bottom:
- KPI tiles: share of expenses with a label, spent on trips, spent on subscriptions.
- Label coverage: by month and by category (labels are incomplete - the page says so first).
- Trips and events: one table each, with an inline bar, days, cost per day and what it consisted of.
- Subscriptions: service x month matrix (months without a payment are marked) and totals per year.
- Other tags (coffee, taxi...): total, purchases, average check, average per month, first use.

Calculations live in ``findash.label_metrics``. Global filters, currency and the one-off switch apply.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, html, no_update

from ...label_metrics import (
    classify_gaps,
    coverage,
    coverage_by,
    group_categories,
    groups,
    other_tags,
    subscription_gaps,
    subscription_matrix,
    subscriptions_by_year,
)
from .. import cache
from ..components import card, empty_figure, graph, kpi_tile, layout_base
from ..filters import Filters, _segmented, period_months
from ..fmt import kpi_money, money, month_label, month_ticks, percent
from ..theme import T, themed

TITLE = "Теги"

TOP_CATEGORIES = 12
GAP_MARK = "?"  # a payment without a label on a similar amount was found
PAUSE_MARK = "пауза"  # no payment at all: the subscription was paused
PAUSE_MARK_SHORT = "п"


# ---------- coverage ----------


def coverage_months_figure(by_month: pd.DataFrame, currency: str) -> go.Figure:
    """Share of the month's expenses (by amount) that have a label. One series, 0-100%."""
    if by_month.empty or not by_month["amount"].sum():
        return empty_figure("Немає витрат за вибраний період", height=160)
    share = by_month["share"].fillna(0.0)
    hover = [
        f"<b>{month_label(m)}</b><br>З тегом: {percent(s)} суми<br>"
        f"{money(lab, currency)} з {money(tot, currency)}<br>Операцій з тегом: {int(n)} з {int(t)}"
        for m, s, lab, tot, n, t in zip(
            by_month["month"],
            share,
            by_month["labeled"],
            by_month["amount"],
            by_month["labeled_transactions"],
            by_month["transactions"],
        )
    ]
    x = [month_label(m) for m in by_month["month"]]
    fig = go.Figure(
        go.Bar(
            x=x,
            y=share,
            marker=dict(color=T.expense, cornerradius=2),
            hovertext=hover,
            hoverinfo="text",
        )
    )
    fig.update_layout(layout_base(height=330, bargap=0.3))
    fig.update_yaxes(
        range=[0, 1],
        tickformat=".0%",
        gridcolor=T.grid,
        zeroline=False,
        tickvals=[0, 0.25, 0.5, 0.75, 1],
        tickfont=dict(color=T.text_2, size=11),
    )
    tick_idx, tick_text = month_ticks(by_month["month"])
    fig.update_xaxes(
        ticks="",
        tickangle=0,
        tickmode="array",
        tickvals=[x[i] for i in tick_idx],
        ticktext=tick_text,
        tickfont=dict(color=T.text_2),
    )
    return fig


def coverage_categories_figure(
    by_cat: pd.DataFrame, currency: str, top: int = TOP_CATEGORIES
) -> go.Figure:
    """Each category's expenses split into "з міткою" and "без мітки", largest categories on top."""
    by_cat = by_cat[by_cat["amount"] > 0].head(top)
    if by_cat.empty:
        return empty_figure("Немає витрат за вибраний період", height=160)
    by_cat = by_cat.iloc[::-1]
    unlabeled = by_cat["amount"] - by_cat["labeled"]
    hover = [
        f"<b>{c}</b><br>З тегом: {money(lab, currency)} ({percent(s)})<br>Усього: {money(a, currency)}"
        for c, lab, s, a in zip(
            by_cat["category"], by_cat["labeled"], by_cat["share"].fillna(0), by_cat["amount"]
        )
    ]
    fig = go.Figure(
        [
            go.Bar(
                name="з тегом",
                x=by_cat["labeled"],
                y=by_cat["category"],
                orientation="h",
                marker=dict(color=T.expense, line=dict(color=T.surface, width=1)),
                hovertext=hover,
                hoverinfo="text",
            ),
            go.Bar(
                name="без тегу",
                x=unlabeled,
                y=by_cat["category"],
                orientation="h",
                marker=dict(color=T.muted, line=dict(color=T.surface, width=1)),
                hovertext=hover,
                hoverinfo="text",
                text=[f" {percent(s)}" for s in by_cat["share"].fillna(0)],
                textposition="outside",
                cliponaxis=False,
                textfont=dict(color=T.text, size=12),
            ),
        ]
    )
    fig.update_layout(
        layout_base(
            height=max(220, 26 * len(by_cat) + 50),
            barmode="stack",
            bargap=0.4,
            showlegend=True,
            margin=dict(l=8, r=60, t=28, b=4),
            legend=dict(
                orientation="h",
                x=0,
                y=1.0,
                yanchor="bottom",
                font=dict(color=T.text_2),
                traceorder="normal",
            ),
        )
    )
    fig.update_xaxes(visible=False)
    fig.update_yaxes(
        automargin=True, ticks="", ticklabelstandoff=10, tickfont=dict(color=T.text, size=12)
    )
    return fig


# ---------- trips and events ----------


def _dates(start, end) -> str:
    if pd.isna(start) or pd.isna(end):
        return "-"
    return f"{start:%d.%m.%Y}" if start == end else f"{start:%d.%m} - {end:%d.%m.%Y}"


def _composition(comp: pd.DataFrame, name: str, total: float, n: int = 3) -> str:
    part = comp[comp["name"] == name]
    items = [f"{c} {percent(a / total)}" for c, a in zip(part["category"], part["amount"])][:n]
    rest = len(part) - n
    return ", ".join(items) + (f" і ще {rest}" if rest > 0 else "")


def sort_groups(table: pd.DataFrame, sort: str) -> pd.DataFrame:
    if sort == "amount":
        return table.sort_values("amount", ascending=False)
    if sort == "per_day":
        return table.sort_values("per_day", ascending=False, na_position="last")
    return table  # already newest first


def groups_table(
    table: pd.DataFrame,
    comp: pd.DataFrame,
    currency: str,
    full: dict[str, float] | None = None,
    sort: str = "date",
    kind: str = "поїздок",
) -> html.Div:
    """Trips or events with an inline bar. ``full`` - amount over all time, to mark a cut-off trip."""
    if table.empty:
        return html.Div(f"Немає {kind} з тегами за вибраний період.", className="text-muted small")
    table = sort_groups(table, sort)
    biggest = table["amount"].max()
    body = []
    for r in table.itertuples():
        partial = full is not None and full.get(r.name, r.amount) - r.amount > 0.5
        name = [r.name] + (
            [
                html.Span(
                    " частково",
                    className="labels-partial",
                    title="Частина платежів поза вибраним періодом",
                )
            ]
            if partial
            else []
        )
        body.append(
            html.Tr(
                [
                    html.Td(name, className="labels-name"),
                    html.Td(_dates(r.start_date, r.end_date), className="text-nowrap text-muted"),
                    html.Td(
                        html.Div(
                            className="labels-bar-track",
                            children=html.Div(
                                className="labels-bar",
                                style={"width": f"{100 * r.amount / biggest:.1f}%"},
                            ),
                        ),
                        className="labels-bar-cell",
                    ),
                    html.Td(
                        money(r.amount, currency), className="text-end text-nowrap fw-semibold"
                    ),
                    html.Td("-" if pd.isna(r.days) else str(int(r.days)), className="text-end"),
                    html.Td(
                        "-" if pd.isna(r.per_day) else money(r.per_day, currency),
                        className="text-end text-nowrap",
                    ),
                    html.Td(
                        _composition(comp, r.name, r.amount), className="text-muted labels-comp"
                    ),
                ]
            )
        )
    head = html.Thead(
        html.Tr(
            [
                html.Th("Назва"),
                html.Th("Дати"),
                html.Th(""),
                html.Th("Сума", className="text-end"),
                html.Th("Днів", className="text-end"),
                html.Th("За день", className="text-end"),
                html.Th("З чого складається"),
            ]
        )
    )
    total = table["amount"].sum()
    foot = html.Tfoot(
        html.Tr(
            [
                html.Td(f"Разом: {len(table)}", colSpan=3),
                html.Td(money(total, currency), className="text-end fw-semibold"),
                html.Td(colSpan=3),
            ]
        )
    )
    return html.Div(
        dbc.Table(
            [head, html.Tbody(body), foot], size="sm", hover=True, className="labels-table mb-0"
        ),
        className="labels-table-wrap",
    )


# ---------- subscriptions ----------


def subscriptions_heatmap(
    matrix: pd.DataFrame,
    gaps: pd.DataFrame,
    currency: str,
    partial_month: pd.Timestamp | None = None,
) -> go.Figure:
    """Services x months. Empty cell = no payment; a short break between paid months is marked:
    "пауза" (nothing similar paid) or "?" (an unlabeled payment on a similar amount). ``gaps`` comes
    from ``classify_gaps``."""
    if matrix.empty:
        return empty_figure("Немає підписок з тегами за вибраний період", height=160)
    months = list(matrix.columns)
    names = list(matrix.index)
    show_values = len(months) <= 12
    status = {(g.name, g.month): g for g in gaps.itertuples()}
    pause_mark = PAUSE_MARK if show_values else PAUSE_MARK_SHORT
    partial_hint = " (неповний місяць)"
    text, hover = [], []
    for name, row in zip(names, matrix.values):
        t_row, h_row = [], []
        for m, v in zip(months, row):
            head = (
                f"<b>{name}</b><br>{month_label(m)}{partial_hint if m == partial_month else ''}: "
            )
            gap = status.get((name, m))
            if v > 0:
                t_row.append(
                    money(v, currency, compact=True).replace("\u00a0грн", "") if show_values else ""
                )
                h_row.append(head + money(v, currency))
            elif gap is not None and gap.status == "unlabeled":
                t_row.append(GAP_MARK)
                h_row.append(
                    head + f"платіж без тегу на схожу суму: {gap.date:%d.%m.%Y}, "
                    f"{money(gap.amount_uah, 'uah')}"
                )
            elif gap is not None:
                t_row.append(pause_mark)
                h_row.append(head + "пауза - платежу немає, схожого без тегу теж")
            else:
                t_row.append("")
                h_row.append(head + "немає платежу")
        text.append(t_row)
        hover.append(h_row)
    x = [
        month_label(m) + ("*" if partial_month is not None and m == partial_month else "")
        for m in months
    ]
    seq = T.sequential()
    color, zmin, zmax = heat_scale(matrix.values)
    fig = go.Figure(
        go.Heatmap(
            z=color,
            x=x,
            y=names,
            colorscale=[[i / (len(seq) - 1), c] for i, c in enumerate(seq)],
            zmin=zmin,
            zmax=zmax,
            hovertext=hover,
            hoverinfo="text",
            xgap=2,
            ygap=2,
            showscale=False,
            text=text,
            texttemplate="%{text}",
            textfont=dict(size=11, color=T.text),
        )
    )
    fig.update_layout(
        layout_base(
            height=max(180, 26 * len(names) + 60),
            plot_bgcolor=T.surface_2,
            margin=dict(l=8, r=8, t=4, b=8),
        )
    )
    fig.update_yaxes(autorange="reversed", automargin=True, ticks="", showgrid=False)
    tick_idx, tick_text = month_ticks(months)
    if partial_month is not None and months[-1] == partial_month and len(months) - 1 in tick_idx:
        tick_text[-1] += "*"
    fig.update_xaxes(
        side="top",
        ticks="",
        showgrid=False,
        automargin=True,
        tickangle=0,
        tickmode="array",
        tickvals=[x[i] for i in tick_idx],
        ticktext=tick_text,
    )
    return fig


def heat_scale(values) -> tuple[list[list[float | None]], float, float]:
    """Colour values for the subscriptions matrix: log of the amount, so one expensive month does not
    wash out all the cheap services. The top is capped at the 95th percentile (rarer peaks are simply the
    darkest) and the bottom sits below the cheapest payment, so even it gets a visible tint. Hover and
    cell texts keep the real amounts."""
    paid = np.asarray(values, dtype=float)
    pos = paid[paid > 0]
    if not len(pos):
        return [[None] * paid.shape[1] for _ in range(paid.shape[0])], 0.0, 1.0
    low = float(np.log(pos.min()))
    high = max(float(np.log(np.percentile(pos, 95))), low + 1e-6)
    zmin = low - (high - low) / 3 if high - low > 1e-3 else low - 1.0
    color = [[float(np.log(v)) if v > 0 else None for v in row] for row in paid]
    return color, zmin, high


def gaps_note(gaps: pd.DataFrame, short: bool = False) -> str:
    """Explain the marks in one short line each, without listing the months: they are in the matrix and
    the hover says the details (date and amount of a similar unlabeled payment)."""
    if gaps.empty:
        return ""
    out = []
    if (gaps["status"] == "pause").any():
        out.append(
            f"«{PAUSE_MARK_SHORT}» - пауза: між оплаченими місяцями платежу немає."
            if short
            else f"«{PAUSE_MARK}» - між оплаченими місяцями платежу немає."
        )
    if (gaps["status"] == "unlabeled").any():
        out.append(
            f"«{GAP_MARK}» - є платіж без тегу на схожу суму, схоже, тег пропущено "
            "(дата й сума - при наведенні)."
        )
    return " ".join(out)


def yearly_table(by_year: pd.DataFrame, currency: str) -> html.Div:
    if by_year.empty:
        return html.Div("Немає підписок з тегами за вибраний період.", className="text-muted small")
    years = list(by_year.columns)
    head = html.Thead(
        html.Tr([html.Th("Сервіс")] + [html.Th(str(y), className="text-end") for y in years])
    )
    body = [
        html.Tr(
            [html.Td(name)]
            + [
                html.Td(money(v, currency) if v else "-", className="text-end text-nowrap")
                for v in row
            ]
        )
        for name, row in zip(by_year.index, by_year.values)
    ]
    foot = html.Tfoot(
        html.Tr(
            [html.Td("Разом", className="fw-semibold")]
            + [
                html.Td(money(v, currency), className="text-end text-nowrap fw-semibold")
                for v in by_year.sum().values
            ]
        )
    )
    return html.Div(
        dbc.Table(
            [head, html.Tbody(body), foot], size="sm", hover=True, className="labels-table mb-0"
        ),
        className="labels-table-wrap",
    )


# ---------- other tags ----------

OTHER_NOTE = (
    "Теги, які не є поїздками, подіями чи підписками, - окремий шар поруч із категоріями. "
    "На місяць - сума за повні місяці від першого використання тегу, поділена на їх кількість."
)


def other_tags_table(table: pd.DataFrame, currency: str) -> html.Div:
    if table.empty:
        return html.Div(
            "Немає витрат з іншими тегами за вибраний період.", className="text-muted small"
        )
    biggest = table["amount"].max()
    body = [
        html.Tr(
            [
                html.Td(r.name, className="labels-name"),
                html.Td(
                    html.Div(
                        className="labels-bar-track",
                        children=html.Div(
                            className="labels-bar",
                            style={"width": f"{100 * r.amount / biggest:.1f}%"},
                        ),
                    ),
                    className="labels-bar-cell",
                ),
                html.Td(money(r.amount, currency), className="text-end text-nowrap fw-semibold"),
                html.Td(str(r.count), className="text-end"),
                html.Td(money(r.mean, currency), className="text-end text-nowrap"),
                html.Td(
                    "-" if pd.isna(r.per_month) else money(r.per_month, currency),
                    className="text-end text-nowrap",
                    title="" if pd.isna(r.per_month) else f"за {r.months} повн. міс.",
                ),
                html.Td(month_label(r.first_month), className="text-end text-nowrap text-muted"),
            ]
        )
        for r in table.itertuples()
    ]
    head = html.Thead(
        html.Tr(
            [
                html.Th("Тег"),
                html.Th(""),
                html.Th("Сума", className="text-end"),
                html.Th("Покупок", className="text-end"),
                html.Th("Середній чек", className="text-end"),
                html.Th("На місяць", className="text-end"),
                html.Th("Перше використання", className="text-end"),
            ]
        )
    )
    return html.Div(
        dbc.Table([head, html.Tbody(body)], size="sm", hover=True, className="labels-table mb-0"),
        className="labels-table-wrap",
    )


# ---------- KPI tiles ----------


def kpi_tiles(
    cov, trips: pd.DataFrame, subs: pd.DataFrame, currency: str, full_months: list[pd.Timestamp]
) -> dbc.Row:
    """``full_months`` - months wholly inside the period and the data: the average per month counts only them."""
    if cov.expenses:
        cov_value = percent(cov.amount_share)
        cov_sub = (
            f"суми витрат має хоч один тег ({cov.labeled} з {cov.expenses} операцій, "
            f"{percent(cov.count_share)}). Решта в аналітиці нижче не видна."
        )
    else:
        cov_value, cov_sub = "-", "Немає витрат за вибраний період"
    trips_total = float(trips["amount"].sum()) if not trips.empty else 0.0
    trips_sub = f"{len(trips)} поїздок з тегом" if len(trips) else "Немає поїздок з тегом"
    subs_total = float(subs.values.sum()) if not subs.empty else 0.0
    if not len(subs):
        subs_sub = "Немає підписок з тегом"
    elif full_months:
        in_full = float(subs.reindex(columns=full_months, fill_value=0.0).values.sum())
        subs_sub = (
            f"{len(subs)} сервісів, в середньому {money(in_full / len(full_months), currency)} на місяць "
            f"(за {len(full_months)} повн. міс.)"
        )
    else:
        subs_sub = f"{len(subs)} сервісів, середнє на місяць - лише за повні місяці"
    return dbc.Row(
        className="g-3 mb-3",
        children=[
            kpi_tile("Покриття тегами", cov_value, cov_sub, "labels-kpi-coverage"),
            kpi_tile("Поїздки", kpi_money(trips_total, currency), trips_sub, "labels-kpi-trips"),
            kpi_tile("Підписки", kpi_money(subs_total, currency), subs_sub, "labels-kpi-subs"),
        ],
    )


# ---------- layout and callbacks ----------


def _sort_control(id_: str) -> dbc.RadioItems:
    return _segmented(
        id_,
        [
            {"label": "За датою", "value": "date"},
            {"label": "За сумою", "value": "amount"},
            {"label": "За день", "value": "per_day"},
        ],
        "date",
    )


DAYS_NOTE = (
    "Сума - платежі з тегом у вибраному періоді (за датою оплати). Вартість за день - лише коли відомо, "
    "скільки днів тривала поїздка чи подія: щоб додати дні, напиши Claude."
)


def layout():
    return html.Div(
        id="labels-body",
        children=[
            html.H1("Теги", className="page-title mb-1"),
            html.Div(
                "Поїздки, події й підписки - лише ті витрати, які мають тег.",
                className="text-muted mb-3",
            ),
            html.Div(id="labels-kpis"),
            dbc.Row(
                className="g-3 mb-3",
                children=[
                    dbc.Col(
                        lg=6,
                        children=card(
                            "labels",
                            "Покриття тегами по місяцях",
                            "частка суми витрат з тегом",
                            graph("labels-coverage-months", 330),
                        ),
                    ),
                    dbc.Col(
                        lg=6,
                        children=card(
                            "labels",
                            "Покриття за категоріями",
                            f"топ-{TOP_CATEGORIES} категорій за сумою",
                            graph("labels-coverage-categories", 360),
                        ),
                    ),
                ],
            ),
            html.Div(
                className="mb-3",
                children=card(
                    "labels",
                    "Поїздки",
                    _sort_control("labels-trips-sort"),
                    html.Div(
                        [
                            html.Div(id="labels-trips"),
                            html.Div(DAYS_NOTE, className="small text-muted mt-1"),
                        ]
                    ),
                ),
            ),
            html.Div(
                className="mb-3",
                children=card(
                    "labels",
                    "Події",
                    _sort_control("labels-events-sort"),
                    html.Div(
                        [
                            html.Div(id="labels-events"),
                            html.Div(DAYS_NOTE, className="small text-muted mt-1"),
                        ]
                    ),
                ),
            ),
            html.Div(
                className="mb-3",
                children=card(
                    "labels",
                    "Підписки по місяцях",
                    "наведи на клітинку - сума",
                    html.Div(
                        [
                            graph("labels-subs-matrix", 180),
                            html.Div(id="labels-subs-note", className="small text-muted"),
                        ]
                    ),
                ),
            ),
            html.Div(
                className="mb-3",
                children=card(
                    "labels",
                    "Підписки за рік",
                    "за календарний рік, у межах вибраного періоду",
                    html.Div(id="labels-subs-years"),
                ),
            ),
            card(
                "labels",
                "Інші теги",
                "кава, таксі тощо · за сумою",
                html.Div(
                    [
                        html.Div(id="labels-other"),
                        html.Div(OTHER_NOTE, className="small text-muted mt-1"),
                    ]
                ),
            ),
        ],
    )


def register(app, data):
    tx, labels, dictionary = data.transactions, data.labels, data.label_dictionary

    def _all_time(f: Filters) -> pd.DataFrame:
        return cache.rows(tx, None, None, f.categories, f.wallets, f.exclude_one_offs, f.labels)

    @app.callback(
        Output("labels-kpis", "children"),
        Output("labels-coverage-months", "figure"),
        Output("labels-coverage-categories", "figure"),
        Output("labels-subs-matrix", "figure"),
        Output("labels-subs-note", "children"),
        Output("labels-subs-years", "children"),
        Input("filters", "data"),
    )
    @cache.memo
    @themed
    def update_page(store):
        if not store:
            return (no_update,) * 6
        f = Filters.from_store(store)
        cur, last = f.currency, f.last_date
        rows = f.rows(tx)
        months = period_months(f, last)
        matrix = (
            subscription_matrix(rows, labels, dictionary, cur, months) if months else pd.DataFrame()
        )
        partial = last.replace(day=1) if last is not None and f.end > last else None
        gaps = (
            classify_gaps(
                subscription_gaps(matrix, complete_until=partial), rows, labels, dictionary
            )
            if not matrix.empty
            else classify_gaps(pd.DataFrame(), rows, labels, dictionary)
        )
        parts = [gaps_note(gaps, short=len(months) > 12)]
        if not matrix.empty:
            parts.append(
                "Чим темніша клітинка, тим більша сума; шкалу стиснуто, щоб дешеві підписки теж було видно."
            )
        if partial is not None and partial in months:
            star = months[-1] == partial and len(months) - 1 in month_ticks(months)[0]
            parts.append(
                f"* неповний місяць: дані до {last:%d.%m.%Y}."
                if star
                else f"Останній місяць неповний: дані до {last:%d.%m.%Y}."
            )
        note = " ".join(p for p in parts if p)
        trips = groups(rows, labels, dictionary, cur, "trip")
        return (
            kpi_tiles(coverage(rows, labels, cur), trips, matrix, cur, f.full_months()),
            coverage_months_figure(coverage_by(rows, labels, cur, "month"), cur),
            coverage_categories_figure(coverage_by(rows, labels, cur, "category"), cur),
            subscriptions_heatmap(matrix, gaps, cur, partial),
            note,
            yearly_table(subscriptions_by_year(rows, labels, dictionary, cur), cur),
        )

    def _groups_callback(output_id: str, sort_id: str, label_type: str, kind: str):
        @app.callback(
            Output(output_id, "children"), Input("filters", "data"), Input(sort_id, "value")
        )
        @cache.memo
        @themed
        def update(store, sort):
            if not store:
                return no_update
            f = Filters.from_store(store)
            rows = f.rows(tx)
            table = groups(rows, labels, dictionary, f.currency, label_type)
            full = groups(_all_time(f), labels, dictionary, f.currency, label_type)
            comp = group_categories(rows, labels, dictionary, f.currency, label_type)
            return groups_table(
                table,
                comp,
                f.currency,
                dict(zip(full["name"], full["amount"])),
                sort or "date",
                kind,
            )

        return update

    @app.callback(Output("labels-other", "children"), Input("filters", "data"))
    @cache.memo
    @themed
    def update_other(store):
        if not store:
            return no_update
        f = Filters.from_store(store)
        table = other_tags(
            f.rows(tx), labels, dictionary, f.currency, _all_time(f), f.full_months()
        )
        return other_tags_table(table, f.currency)

    _groups_callback("labels-trips", "labels-trips-sort", "trip", "поїздок")
    _groups_callback("labels-events", "labels-events-sort", "event", "подій")
