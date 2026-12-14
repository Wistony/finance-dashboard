"""The Dash app: sidebar with pages, global filters, page routing."""

from __future__ import annotations

import dash_bootstrap_components as dbc
import pandas as pd
from dash import Dash, Input, Output, State, dcc, html

from ..pipeline import Dataset
from .filters import filter_bar, resolve_period
from .pages import PAGES

SIDEBAR_STYLE = {"position": "fixed", "top": 0, "left": 0, "bottom": 0, "width": "13rem",
                 "padding": "1.5rem 1rem", "background": "#f6f7f9", "borderRight": "1px solid #e3e5e8"}
CONTENT_STYLE = {"marginLeft": "14rem", "padding": "1.5rem 2rem"}


def _quality_badge(data: Dataset) -> html.Div:
    errors = [i for i in data.report.issues if i.severity == "error"]
    warnings = [i for i in data.report.issues if i.severity == "warning"]
    if not errors and not warnings:
        return html.Div("Дані без зауважень", className="small text-success mt-4")
    color = "danger" if errors else "warning"
    return dbc.Alert(className="small mt-4 p-2", color=color, children=[
        html.Div(f"Помилок: {len(errors)}, попереджень: {len(warnings)}"),
        html.Ul([html.Li(i.message) for i in errors + warnings], className="mb-0 ps-3"),
    ])


def create_app(data: Dataset) -> Dash:
    tx = data.transactions
    first, last = tx["date"].min(), tx["date"].max()
    one_off_names = [r.get("name", "?") for r in data.one_off_rules]

    app = Dash(__name__, suppress_callback_exceptions=True,
               title="Фінанси")
    sidebar = html.Div(style=SIDEBAR_STYLE, children=[
        html.H5("Фінанси", className="mb-1"),
        html.Div(f"Дані: {first:%d.%m.%Y} - {last:%d.%m.%Y}", className="small text-muted mb-3"),
        dbc.Nav(vertical=True, pills=True, children=[
            dbc.NavLink(page.TITLE, href=path, active="exact") for path, page in PAGES.items()
        ]),
        _quality_badge(data),
    ])
    app.layout = html.Div([
        dcc.Location(id="url"),
        sidebar,
        html.Div(style=CONTENT_STYLE, children=[filter_bar(tx, one_off_names), html.Hr(),
                                                html.Div(id="page")]),
    ])

    @app.callback(Output("f-dates", "start_date"), Output("f-dates", "end_date"),
                  Input("f-preset", "value"))
    def show_preset_dates(preset):
        if preset == "custom":
            return dash_no_update(), dash_no_update()
        start, end = resolve_period(preset, last, first)
        return start.date(), end.date()

    @app.callback(Output("filters", "data"),
                  Input("f-preset", "value"), Input("f-dates", "start_date"), Input("f-dates", "end_date"),
                  Input("f-categories", "value"), Input("f-wallets", "value"),
                  Input("f-currency", "value"), Input("f-one-offs", "value"))
    def collect_filters(preset, d_start, d_end, categories, wallets, currency, one_offs):
        start, end = resolve_period("custom" if d_start and d_end else preset, last, first, d_start, d_end)
        return {"start": start.isoformat(), "end": end.isoformat(), "categories": categories or [],
                "wallets": wallets or [], "currency": currency, "exclude_one_offs": bool(one_offs),
                "last_date": pd.Timestamp(last).isoformat()}

    @app.callback(Output("page", "children"), Input("url", "pathname"))
    def route(path):
        page = PAGES.get(path or "/", PAGES["/"])
        return page.layout()

    for page in PAGES.values():
        page.register(app, data)
    return app


def dash_no_update():
    from dash import no_update
    return no_update
