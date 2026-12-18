"""Trips and events page: what the letters say about train rides, hotel stays and tickets to events.

Blocks, top to bottom:
- KPI tiles: train rides (letters with tickets), spent on tickets, nights in booked hotels.
- Rides per month (bars) and routes: station of departure and the train's direction.
- Hotel stays by city (Booking) and the list of stays.
- Events: what the tickets were for.

Calculations live in ``findash.gmail``. Only the period and currency filters apply.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, html, no_update

from ... import gmail as G
from .. import cache
from ..components import (
    card,
    empty_figure,
    graph,
    kpi_tile,
    layout_base,
    method_details,
    month_axis,
)
from ..filters import Filters
from ..fmt import kpi_money, money, month_label
from ..theme import T, themed

TITLE = "Поїздки й події"
# e-mails have no Spendee category, wallet, tag or one-off mark: these filters are dimmed here
IGNORED_FILTERS = frozenset({"categories", "wallets", "labels", "one_offs"})
ROUTES = 12
STAYS = 12


def _n(value: float) -> str:
    return f"{value:,.0f}".replace(",", "\u00a0")


def _money(value, currency: str) -> str:
    return money(value, currency) if pd.notna(value) else "-"


# ---------- KPI tiles ----------


def kpi_tiles(t: dict, stays: pd.DataFrame, currency: str) -> dbc.Row:
    nights = int(stays["nights"].sum()) if not stays.empty else 0
    cities = stays["city"].nunique() if not stays.empty else 0
    refunds = f" · повернень {t['refunds']}" if t["refunds"] else ""
    return dbc.Row(
        className="g-3 mb-3",
        children=[
            kpi_tile(
                "Поїздки потягом",
                _n(t["trips"]),
                f"листів із квитками · {t['several']} на кількох людей · "
                f"місяців із поїздками: {t['months']}",
                "trips-kpi-rides",
            ),
            kpi_tile(
                "Витрачено на квитки",
                kpi_money(t["spent"], currency),
                f"середній лист {_money(t['average'], currency)}{refunds}",
                "trips-kpi-spent",
            ),
            kpi_tile(
                "Ночей у готелях",
                _n(nights),
                f"бронювань {len(stays)} · міст {cities}",
                "trips-kpi-nights",
            ),
        ],
    )


# ---------- charts ----------


def rides_figure(trains: pd.DataFrame) -> go.Figure:
    per = G.train_months(trains)
    if per.empty:
        return empty_figure("Немає поїздок за вибраний період", height=280)
    total = per.groupby("month")["trips"].sum()
    months = pd.date_range(total.index.min(), total.index.max(), freq="MS")
    total = total.reindex(months, fill_value=0)
    detail = per.groupby("month").apply(
        lambda g: "<br>".join(f"з {s}: {n}" for s, n in zip(g["from_station"], g["trips"])),
        include_groups=False,
    )
    x = [month_label(m) for m in months]
    fig = go.Figure(
        go.Bar(
            x=x,
            y=total.values,
            marker=dict(color=T.expense, cornerradius=2),
            hovertext=[
                f"<b>{lab}</b><br>поїздок: {n}" + (f"<br>{detail[m]}" if m in detail.index else "")
                for lab, n, m in zip(x, total.values, months)
            ],
            hoverinfo="text",
        )
    )
    fig.update_layout(layout_base(height=280, bargap=0.3))
    fig.update_yaxes(gridcolor=T.grid, tickfont=dict(color=T.text_2, size=11), dtick=1)
    fig.update_xaxes(ticks="", tickfont=dict(color=T.text_2))
    return month_axis(fig, months, x)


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
        dbc.Table([th, body], size="sm", className="trips-table mb-0"), className="trips-table-wrap"
    )


def _none(text: str) -> html.Div:
    return html.Div(text, className="text-muted small")


def routes_table(r: pd.DataFrame, currency: str) -> html.Div:
    if r.empty:
        return _none("Немає поїздок.")
    rows = [
        [
            x.from_station or "-",
            x.direction,
            _n(x.trips),
            _n(x.several),
            _money(x.amount, currency),
            _money(x.average, currency),
            f"{x.last:%d.%m.%Y}",
        ]
        for x in r.head(ROUTES).itertuples(index=False)
    ]
    return _table(
        ["Звідки", "Напрямок потяга", "Разів", "На кількох", "Сума", "Середня", "Остання"],
        rows,
        {2, 3, 4, 5, 6},
    )


def cities_table(c: pd.DataFrame, currency: str) -> html.Div:
    if c.empty:
        return _none("Немає бронювань.")
    rows = [
        [
            x.city,
            _n(x.stays),
            _n(x.nights),
            _money(x.amount, currency),
            _money(x.per_night, currency),
        ]
        for x in c.itertuples(index=False)
    ]
    return _table(["Місто", "Бронювань", "Ночей", "Сума", "За ніч"], rows, {1, 2, 3, 4})


def stays_table(s: pd.DataFrame, currency: str) -> html.Div:
    if s.empty:
        return _none("Немає бронювань.")
    rows = [
        [
            f"{x.checkin:%d.%m.%Y} - {x.checkout:%d.%m.%Y}",
            x.city,
            x.property,
            _n(x.nights),
            _money(getattr(x, f"amount_{currency}"), currency),
        ]
        for x in s.head(STAYS).itertuples(index=False)
    ]
    return _table(["Дати", "Місто", "Житло", "Ночей", "Сума"], rows, {3, 4})


def events_table(e: pd.DataFrame, currency: str) -> html.Div:
    if e.empty:
        return _none("Немає квитків на події за вибраний період.")
    rows = []
    for x in e.itertuples(index=False):
        when = f"{x.event_time:%d.%m.%Y}" if pd.notna(x.event_time) else "-"
        place = ", ".join(v for v in (x.city, x.venue) if v)
        tickets = _n(x.tickets) if pd.notna(x.tickets) else "-"
        rows.append(
            [
                f"{x.date:%d.%m.%Y}",
                x.title,
                place or "-",
                when,
                tickets,
                _money(getattr(x, f"amount_{currency}"), currency),
            ]
        )
    return _table(["Куплено", "Подія", "Де", "Коли", "Квитків", "Сума"], rows, {4, 5})


METHOD = (
    "Дані - з листів у пошті. У листі Укрзалізниці є потяг, станція відправлення і дата, але немає станції "
    "прибуття й ціни: тому «Напрямок потяга» - його кінцева станція, а сума - оплата Укрзалізниці в "
    "виписці Mono, найближча до часу листа. «На кількох» - лист із кількома квитками. Бронювання - "
    "підтверджені в Booking (скасовані не враховано); сума - з листа, хоча на місці могли взяти трохи "
    "іншу."
)


# ---------- layout and callbacks ----------


def _row(*cards) -> html.Div:
    return html.Div(className="trips-row", children=list(cards))


def layout():
    return html.Div(
        id="trips-body",
        children=[
            html.H1(TITLE, className="page-title mb-1"),
            html.Div(id="trips-subtitle", className="text-muted mb-3"),
            html.Div(id="trips-kpis"),
            _row(
                card("trips", "Поїздки потягом", "по місяцях", graph("trips-rides", 280)),
                card("trips", "Маршрути", "звідки і куди йшов потяг", html.Div(id="trips-routes")),
            ),
            _row(
                card("trips", "Житло по містах", "бронювання Booking", html.Div(id="trips-cities")),
                card("trips", "Бронювання", "останні", html.Div(id="trips-stays")),
            ),
            html.Div(
                className="trips-row trips-row-wide",
                children=card(
                    "trips", "Події", "на що купували квитки", html.Div(id="trips-events")
                ),
            ),
            method_details(METHOD),
        ],
    )


OUTPUTS = [
    ("trips-subtitle", "children"),
    ("trips-kpis", "children"),
    ("trips-rides", "figure"),
    ("trips-routes", "children"),
    ("trips-cities", "children"),
    ("trips-stays", "children"),
    ("trips-events", "children"),
]


def page(g: G.Gmail, f: Filters) -> tuple:
    """Everything the page shows for the filters (the callback's answer)."""
    cur = f.currency
    if g.empty:
        note = "Листів немає. Напиши Claude, щоб він вивантажив квитки й бронювання з пошти."
        return (note, None, empty_figure("Немає даних", height=280), None, None, None, None)
    trains = G.select_trains(g, f.start, f.end)
    stays = G.select_stays(g, f.start, f.end)
    events = G.select_events(g, f.start, f.end)
    subtitle = f"Листи за {f.start:%d.%m.%Y} - {f.shown_end():%d.%m.%Y}."
    return (
        subtitle,
        kpi_tiles(G.train_totals(trains, cur), stays, cur),
        rides_figure(trains),
        routes_table(G.routes(trains, cur), cur),
        cities_table(G.stays_by_city(stays, cur), cur),
        stays_table(stays, cur),
        events_table(events, cur),
    )


def register(app, data):
    @app.callback(*[Output(i, p) for i, p in OUTPUTS], Input("filters", "data"))
    @cache.memo
    @themed
    def update_page(store):
        if not store:
            return (no_update,) * len(OUTPUTS)
        return page(data.gmail, Filters.from_store(store))
