"""The Dash app: sidebar with pages, global filters, page routing."""

from __future__ import annotations

import dash_bootstrap_components as dbc
import pandas as pd
from dash import Dash, Input, Output, State, dcc, html, no_update

from ..pipeline import Dataset
from .filters import _segmented, filter_bar, resolve_period, select_labels, selection
from .pages import PAGES
from .theme import DEFAULT_THEME, THEME_LABELS, get_theme


def _quality_badge(data: Dataset) -> html.Div:
    errors = [i for i in data.report.issues if i.severity == "error"]
    warnings = [i for i in data.report.issues if i.severity == "warning"]
    if not errors and not warnings:
        return html.Div([html.Span(className="dot-ok"), "Дані без зауважень"], className="sidebar-status")
    color = "danger" if errors else "warning"
    return dbc.Alert(className="small mt-4 p-2", color=color, children=[
        html.Div(f"Помилок: {len(errors)}, попереджень: {len(warnings)}"),
        html.Ul([html.Li(i.message) for i in errors + warnings], className="mb-0 ps-3"),
    ])


def _theme_switch() -> dbc.RadioItems:
    """Editorial or clean look; remembered in the browser between visits."""
    switch = _segmented("f-theme", [{"label": v, "value": k} for k, v in THEME_LABELS.items()],
                        DEFAULT_THEME, "seg-theme")
    switch.persistence = True
    switch.persistence_type = "local"
    return switch


def create_app(data: Dataset) -> Dash:
    tx = data.transactions
    first, last = tx["date"].min(), tx["date"].max()
    one_off_names = [r.get("name", "?") for r in data.one_off_rules]

    app = Dash(__name__, suppress_callback_exceptions=True,
               title="Фінанси")
    sidebar = html.Div(className="sidebar", children=[
        html.Div(className="brand", children=["Фінанси", html.Span("доходи і витрати", className="brand-sub")]),
        dbc.Nav(vertical=True, className="side-nav", children=[
            dbc.NavLink(page.TITLE, href=path, active="exact") for path, page in PAGES.items()
        ]),
        html.Div(className="sidebar-foot", children=[
            html.Div("Стиль", className="sidebar-label"),
            _theme_switch(),
            html.Div(f"Дані: {first:%d.%m.%Y} - {last:%d.%m.%Y}", className="mt-3"),
            _quality_badge(data),
        ]),
    ])
    default = get_theme(DEFAULT_THEME)
    app.layout = html.Div(id="app-root", className=f"app theme-{default.name}", style=default.css_vars(), children=[
        dcc.Location(id="url"),
        sidebar,
        html.Main(className="content", children=[filter_bar(tx, one_off_names),
                                                 html.Div(id="page", className="page")]),
    ])

    all_categories = sorted(tx.loc[tx["kind"].isin(["income", "expense"]), "category"].dropna().unique())
    all_wallets = sorted(tx["wallet"].unique())

    def _select_state(value, everything, all_text, some_text):
        """Untick everything (or press x) -> back to all ticked; style the trigger for "all"."""
        if not value:
            return everything, select_labels(everything, everything, all_text, some_text), "select-all"
        all_ticked = not selection(value, everything)
        return (no_update, select_labels(value, everything, all_text, some_text),
                "select-all" if all_ticked else "")

    @app.callback(Output("f-categories", "value"), Output("f-categories", "labels"),
                  Output("f-categories", "className"), Input("f-categories", "value"))
    def categories_state(value):
        return _select_state(value, all_categories, "Усі категорії", "Категорії")

    @app.callback(Output("f-wallets", "value"), Output("f-wallets", "labels"),
                  Output("f-wallets", "className"), Input("f-wallets", "value"))
    def wallets_state(value):
        return _select_state(value, all_wallets, "Усі гаманці", "Гаманці")

    @app.callback(Output("app-root", "className"), Output("app-root", "style"), Input("f-theme", "value"))
    def apply_theme(name):
        theme = get_theme(name)
        return f"app theme-{theme.name}", theme.css_vars()

    @app.callback(Output("f-period-text", "children"), Output("f-dates-wrap", "className"),
                  Output("f-period-text", "className"), Input("filters", "data"), Input("f-preset", "value"))
    def show_period(store, preset):
        custom = preset == "custom"
        if not store:
            return "", "filter-dates" + ("" if custom else " d-none"), "filter-period-text"
        start, end = pd.Timestamp(store["start"]), min(pd.Timestamp(store["end"]), pd.Timestamp(last).normalize())
        text = f"{start:%d.%m.%Y} - {end:%d.%m.%Y}"
        return (text, "filter-dates" + ("" if custom else " d-none"),
                "filter-period-text" + (" d-none" if custom else ""))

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
                  Input("f-currency", "value"), Input("f-one-offs", "value"), Input("f-theme", "value"))
    def collect_filters(preset, d_start, d_end, categories, wallets, currency, one_offs, theme):
        start, end = resolve_period("custom" if d_start and d_end else preset, last, first, d_start, d_end)
        return {"start": start.isoformat(), "end": end.isoformat(), "categories": selection(categories, all_categories),
                "wallets": selection(wallets, all_wallets), "currency": currency, "exclude_one_offs": one_offs == "exclude",
                "last_date": pd.Timestamp(last).isoformat(), "theme": theme or DEFAULT_THEME}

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
