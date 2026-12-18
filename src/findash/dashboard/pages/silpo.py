"""Silpo page: what the receipts say about groceries.

Blocks, top to bottom:
- KPI tiles: spent (receipts, average check), discounts (share of the price without them), bonuses.
- Product categories (bars) and category x month (heat map).
- Personal price index of products bought in at least 3 months (UAH and USD) and their price changes.
- Discounts and bonuses per month; card payments at the chain with and without a receipt.
- Top products by spending and by frequency.
- Purchase sizes (small top-ups vs big shopping) and stores.

Calculations live in ``findash.silpo``. Only the period and currency filters apply: receipts have
products, not Spendee categories or wallets.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, html, no_update

from ... import silpo as S
from .. import cache
from ..components import (
    GAP,
    bar_label_font,
    card,
    empty_figure,
    graph,
    kpi_tile,
    layout_base,
    method_details,
    month_axis,
)
from ..filters import Filters
from ..fmt import kpi_money, money, month_label, percent
from ..theme import T, money_axis, themed

TITLE = "Сільпо"
# receipts have no Spendee category, wallet, tag or one-off mark: these filters are dimmed here
IGNORED_FILTERS = frozenset({"categories", "wallets", "labels", "one_offs"})
TOP = 10
PRICE_ROWS = 12


def _n(value: float) -> str:
    return f"{value:,.0f}".replace(",", "\u00a0")


# ---------- KPI tiles ----------


def kpi_tiles(t: dict, currency: str) -> dbc.Row:
    return dbc.Row(
        className="g-3 mb-3",
        children=[
            kpi_tile(
                "Витрачено в Сільпо",
                kpi_money(t["paid"], currency),
                f"{_n(t['receipts'])} чеків · середній чек {money(t['check'], currency)} · "
                f"{t['items_per_receipt']:.1f} позицій".replace(".", ","),
                "silpo-kpi-paid",
            ),
            kpi_tile(
                "Знижки",
                kpi_money(t["discount"], currency),
                f"{percent(t['discount_rate'])} від цін без знижок",
                "silpo-kpi-discount",
            ),
            kpi_tile(
                "Бали",
                kpi_money(t["bonuses_used"], currency),
                f"оплачено балами · нараховано {_n(t['bonuses_earned'])} балів",
                "silpo-kpi-bonuses",
            ),
        ],
    )


# ---------- charts ----------


def category_bars(cats: pd.DataFrame, currency: str) -> go.Figure:
    if cats.empty:
        return empty_figure("Немає товарів за вибраний період")
    cats = cats.iloc[::-1]
    fig = go.Figure(
        go.Bar(
            x=cats["amount"],
            y=cats["category"],
            orientation="h",
            marker=dict(color=T.expense, cornerradius=2),
            text=[
                f"{GAP}{money(a, currency)} · {percent(s)}"
                for a, s in zip(cats["amount"], cats["share"])
            ],
            textposition="outside",
            cliponaxis=False,
            textfont=bar_label_font(),
            hoverinfo="skip",
        )
    )
    fig.update_layout(
        layout_base(
            height=max(220, 28 * len(cats) + 20), bargap=0.4, margin=dict(l=8, r=150, t=4, b=4)
        )
    )
    fig.update_xaxes(visible=False, range=[0, cats["amount"].max() * 1.02])
    fig.update_yaxes(
        automargin=True,
        ticks="",
        ticklabelstandoff=10,
        tickfont=dict(color=T.text, size=12, weight=500),
    )
    return fig


def category_heatmap(table: pd.DataFrame, currency: str) -> go.Figure:
    if table.empty:
        return empty_figure("Немає товарів за вибраний період")
    months = list(table.columns)
    x = [month_label(m) for m in months]
    hover = [
        [f"<b>{c}</b><br>{month_label(m)}: {money(v, currency)}" for m, v in zip(months, row)]
        for c, row in zip(table.index, table.values)
    ]
    steps = T.sequential()
    fig = go.Figure(
        go.Heatmap(
            z=table.values,
            x=x,
            y=list(table.index),
            colorscale=[[i / (len(steps) - 1), c] for i, c in enumerate(steps)],
            showscale=False,
            xgap=2,
            ygap=2,
            hovertext=hover,
            hoverinfo="text",
        )
    )
    fig.update_layout(
        layout_base(height=max(240, 28 * len(table) + 60), margin=dict(l=8, r=8, t=4, b=8))
    )
    fig.update_yaxes(
        autorange="reversed", automargin=True, ticks="", tickfont=dict(color=T.text, size=12)
    )
    fig.update_xaxes(ticks="", tickfont=dict(color=T.text_2, size=11))
    return month_axis(fig, months, x)


def index_figure(idx: pd.DataFrame) -> go.Figure:
    if len(idx) < 2:
        return empty_figure("Потрібно щонайменше два місяці з повторними покупками", height=300)
    x = [month_label(m) for m in idx["month"]]
    fig = go.Figure()
    for cur, name, color, dash in (
        ("uah", "у гривнях", T.text, "solid"),
        ("usd", "у доларах", T.income, "dash"),
    ):
        values = idx[f"index_{cur}"]
        fig.add_trace(
            go.Scatter(
                x=x,
                y=values,
                name=name,
                mode="lines+markers",
                line=dict(color=color, width=2, dash=dash),
                marker=dict(size=6, color=color),
                hovertext=[
                    f"<b>{m}</b> · {name}<br>{percent(v / 100 - 1, signed=True)} до першого місяця · "
                    f"товарів: {n}"
                    for m, v, n in zip(x, values, idx["products"])
                ],
                hoverinfo="text",
            )
        )
        fig.add_annotation(
            x=x[-1],
            y=values.iloc[-1],
            text=f"{name} {percent(values.iloc[-1] / 100 - 1, signed=True)}",
            showarrow=False,
            xanchor="left",
            xshift=8,
            yshift=9 if cur == "uah" else -9,
            font=dict(color=color, size=12, weight=600),
        )
    fig.add_hline(y=100, line=dict(color=T.axis, width=1))
    fig.update_layout(layout_base(height=300, margin=dict(l=8, r=130, t=8, b=8)))
    fig.update_yaxes(gridcolor=T.grid, zeroline=False, tickfont=dict(color=T.text_2, size=11))
    fig.update_xaxes(ticks="", showgrid=False, tickfont=dict(color=T.text_2))
    return month_axis(fig, idx["month"], x)


def discount_figure(m: pd.DataFrame, currency: str) -> go.Figure:
    if m.empty:
        return empty_figure("Немає чеків за вибраний період", height=280)
    x = [month_label(v) for v in m["month"]]
    fig = go.Figure()
    for col, name, color in (
        ("discount", "знижки", T.income),
        ("bonuses_used", "оплачено балами", T.expense),
    ):
        fig.add_trace(
            go.Bar(
                x=x,
                y=m[col],
                name=name,
                marker=dict(color=color, cornerradius=2),
                hovertext=[
                    f"<b>{lab}</b><br>{name}: {money(v, currency)}"
                    + (f"<br>{percent(r)} від цін без знижок" if col == "discount" else "")
                    for lab, v, r in zip(x, m[col], m["discount_rate"])
                ],
                hoverinfo="text",
            )
        )
    fig.update_layout(
        layout_base(
            height=280,
            barmode="group",
            bargap=0.3,
            showlegend=True,
            legend=dict(orientation="h", y=1.1, x=0),
            margin=dict(l=8, r=8, t=30, b=8),
        )
    )
    top = float(m[["discount", "bonuses_used"]].to_numpy().max() or 1)
    money_axis(fig, 0, top, currency)
    fig.update_yaxes(gridcolor=T.grid, tickfont=dict(color=T.text_2, size=11))
    fig.update_xaxes(ticks="", tickfont=dict(color=T.text_2))
    return month_axis(fig, m["month"], x)


def coverage_figure(cov: pd.DataFrame) -> go.Figure:
    if cov.empty:
        return empty_figure("Немає оплат карткою Mono в Сільпо за вибраний період", height=280)
    x = [month_label(v) for v in cov["month"]]
    without = cov["payments"] - cov["with_receipt"]
    fig = go.Figure()
    for y, name, color in (
        (cov["with_receipt"], "з чеком", T.income),
        (without, "без чека", T.muted),
    ):
        fig.add_trace(
            go.Bar(
                x=x,
                y=y,
                name=name,
                marker=dict(color=color, cornerradius=2),
                hovertext=[f"<b>{lab}</b><br>{name}: {int(v)}" for lab, v in zip(x, y)],
                hoverinfo="text",
            )
        )
    fig.update_layout(
        layout_base(
            height=280,
            barmode="stack",
            bargap=0.3,
            showlegend=True,
            legend=dict(orientation="h", y=1.1, x=0),
            margin=dict(l=8, r=8, t=30, b=8),
        )
    )
    fig.update_yaxes(gridcolor=T.grid, tickfont=dict(color=T.text_2, size=11))
    fig.update_xaxes(ticks="", tickfont=dict(color=T.text_2))
    return month_axis(fig, cov["month"], x)


# ---------- tables ----------


def _table(head: list[str], rows: list[list], right: set[int]) -> html.Div:
    th = html.Thead(
        html.Tr(
            [html.Th(h, className="text-end" if i in right else None) for i, h in enumerate(head)]
        )
    )
    body = html.Tbody(
        [
            html.Tr(
                [
                    html.Td(v, className="text-end text-nowrap" if i in right else None)
                    for i, v in enumerate(r)
                ]
            )
            for r in rows
        ]
    )
    return html.Div(
        dbc.Table([th, body], size="sm", className="silpo-table mb-0"), className="silpo-table-wrap"
    )


def price_table(ch: pd.DataFrame) -> html.Div:
    if ch.empty:
        return html.Div(
            "Немає товарів, куплених щонайменше у 3 різних місяцях.", className="text-muted small"
        )
    rows = [
        [
            r.name,
            r.unit,
            f"{money(r.first_price, 'uah')} ({month_label(r.first_month)})",
            f"{money(r.last_price, 'uah')} ({month_label(r.last_month)})",
            html.Span(
                percent(r.change, signed=True),
                className="silpo-up"
                if r.change > 0.005
                else "silpo-down"
                if r.change < -0.005
                else None,
            ),
        ]
        for r in ch.head(PRICE_ROWS).itertuples(index=False)
    ]
    return _table(["Товар", "Од.", "Було", "Стало", "Зміна"], rows, {2, 3, 4})


def products_table(top: pd.DataFrame, currency: str) -> html.Div:
    if top.empty:
        return html.Div("Немає товарів.", className="text-muted small")
    rows = [
        [r.name, r.category, _n(r.times), money(r.amount, currency)]
        for r in top.itertuples(index=False)
    ]
    return _table(["Товар", "Категорія", "Чеків", "Сума"], rows, {2, 3})


def frequent_table(top: pd.DataFrame) -> html.Div:
    if top.empty:
        return html.Div("Немає товарів.", className="text-muted small")
    rows = [[r.name, r.category, _n(r.times)] for r in top.itertuples(index=False)]
    return _table(["Товар", "Категорія", "Чеків"], rows, {2})


def sizes_table(sizes: pd.DataFrame) -> html.Div:
    rows = [
        [r.size, _n(r.receipts), money(r.amount_uah, "uah"), percent(r.share)]
        for r in sizes.itertuples(index=False)
    ]
    return _table(["Чек", "Чеків", "Сума", "Частка"], rows, {1, 2, 3})


def stores_table(st: pd.DataFrame, currency: str) -> html.Div:
    rows = [
        [r.city, r.store, _n(r.receipts), money(r.amount, currency)]
        for r in st.itertuples(index=False)
    ]
    return _table(["Місто", "Магазин", "Чеків", "Сума"], rows, {2, 3})


def coverage_caption(cov: pd.DataFrame) -> str:
    if cov.empty:
        return ""
    n, with_r = int(cov["payments"].sum()), int(cov["with_receipt"].sum())
    missing = cov["amount_uah"].sum() - cov["amount_with_receipt_uah"].sum()
    return (
        f"{with_r} з {n} оплат карткою Mono мають чек. Без чека - {n - with_r} оплат на "
        f"{money(missing, 'uah')}: імовірно, картку Сільпо тоді не сканували, тож їхнього складу не видно."
    )


METHOD = (
    "Чеки - з особистого кабінету Сільпо (історія близько року). Ціни товарів уже зі знижками; "
    "знижка й бали відомі лише на весь чек. Індекс цін: для кожного товару, купленого щонайменше у 3 місяцях, "
    "медіанна ціна місяця ділиться на його ж середню ціну, а місяць - зважене за витратами середнє цих відношень "
    "(перший місяць = 100). Тож новий дорогий товар не видається за подорожчання, а акції знижують ціну місяця. "
    "Категорії товарів - за першим словом назви; нерозпізнані йдуть в «Інше» (напиши Claude, щоб доповнити розкладку)."
)


# ---------- layout and callbacks ----------


def _row(*cards) -> html.Div:
    return html.Div(className="silpo-row", children=list(cards))


def layout():
    return html.Div(
        id="silpo-body",
        children=[
            html.H1(TITLE, className="page-title mb-1"),
            html.Div(id="silpo-subtitle", className="text-muted mb-3"),
            html.Div(id="silpo-kpis"),
            _row(
                card(
                    "silpo",
                    "Категорії товарів",
                    "сума позицій у чеках",
                    graph("silpo-categories", 360),
                ),
                card("silpo", "Категорії по місяцях", "", graph("silpo-category-months", 360)),
            ),
            _row(
                card(
                    "silpo",
                    "Мій індекс цін",
                    "ті самі товари, перший місяць = 100",
                    graph("silpo-index", 300),
                ),
                card(
                    "silpo",
                    "Як змінились ціни",
                    "товари з найбільшими витратами",
                    html.Div(id="silpo-prices"),
                ),
            ),
            _row(
                card("silpo", "Знижки й бали", "по місяцях", graph("silpo-discounts", 280)),
                card(
                    "silpo",
                    "Покупки з чеком",
                    "оплати карткою Mono в Сільпо",
                    html.Div(
                        [
                            graph("silpo-coverage", 280),
                            html.Div(id="silpo-coverage-note", className="small text-muted"),
                        ]
                    ),
                ),
            ),
            _row(
                card("silpo", "Найбільші витрати", "топ товарів", html.Div(id="silpo-top")),
                card(
                    "silpo", "Найчастіші покупки", "у скількох чеках", html.Div(id="silpo-frequent")
                ),
            ),
            _row(
                card(
                    "silpo",
                    "Розмір покупок",
                    "дрібні докупки чи великий закуп",
                    html.Div(id="silpo-sizes"),
                ),
                card("silpo", "Магазини", "", html.Div(id="silpo-stores")),
            ),
            method_details(METHOD),
        ],
    )


OUTPUTS = [
    ("silpo-subtitle", "children"),
    ("silpo-kpis", "children"),
    ("silpo-categories", "figure"),
    ("silpo-category-months", "figure"),
    ("silpo-index", "figure"),
    ("silpo-prices", "children"),
    ("silpo-discounts", "figure"),
    ("silpo-coverage", "figure"),
    ("silpo-coverage-note", "children"),
    ("silpo-top", "children"),
    ("silpo-frequent", "children"),
    ("silpo-sizes", "children"),
    ("silpo-stores", "children"),
]


def page(s: S.Silpo, f: Filters) -> tuple:
    """Everything the page shows for the filters (the callback's answer)."""
    cur = f.currency
    if s.empty:
        note = "Чеків Сільпо немає. Напиши Claude, щоб він вивантажив чеки з кабінету Сільпо."
        empty = empty_figure("Немає чеків")
        return (note, None, empty, empty, empty, None, empty, empty, "", None, None, None, None)
    part = S.select(s, f.start, f.end)
    first, last = s.receipts["date"].min(), s.receipts["date"].max()
    subtitle = (
        f"Чеки за {max(f.start, first):%d.%m.%Y} - {min(f.end, last):%d.%m.%Y} "
        f"(усі чеки: {first:%d.%m.%Y} - {last:%d.%m.%Y})."
    )
    if part.empty:
        empty = empty_figure("Немає чеків за вибраний період")
        return (subtitle, None, empty, empty, empty, None, empty, empty, "", None, None, None, None)
    cov = S.coverage(part)
    return (
        subtitle,
        kpi_tiles(S.totals(part, cur), cur),
        category_bars(S.by_category(part.items, cur), cur),
        category_heatmap(S.category_month(part.items, cur), cur),
        index_figure(S.price_index(part.items)),
        price_table(S.price_changes(part.items)),
        discount_figure(S.monthly(part, cur), cur),
        coverage_figure(cov),
        coverage_caption(cov),
        products_table(S.top_products(part.items, cur, TOP), cur),
        frequent_table(S.frequent_products(part.items, TOP)),
        sizes_table(S.check_sizes(part.receipts)),
        stores_table(S.stores(part.receipts, cur), cur),
    )


def register(app, data):
    @app.callback(*[Output(i, p) for i, p in OUTPUTS], Input("filters", "data"))
    @cache.memo
    @themed
    def update_page(store):
        if not store:
            return (no_update,) * len(OUTPUTS)
        return page(data.silpo, Filters.from_store(store))
