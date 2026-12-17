"""The Dash app: sidebar with pages, global filters, page routing."""

from __future__ import annotations

import dash_bootstrap_components as dbc
import pandas as pd
from dash import Dash, Input, Output, ctx, dcc, html, no_update

from ..pipeline import Dataset
from .filters import _segmented, filter_bar, resolve_period, select_state, selection, tags_state
from .pages import PAGES
from .theme import DEFAULT_THEME, THEME_LABELS, get_theme


_SEVERITY_LABELS = {"error": "Помилка", "warning": "Попередження"}
MAX_DETAILS = 5


def _plural(n: int, one: str, few: str, many: str) -> str:
    """Ukrainian noun form for a count: 1 неточність, 3 неточності, 5 неточностей."""
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _quality_issues(data: Dataset) -> list:
    errors = [i for i in data.report.issues if i.severity == "error"]
    warnings = [i for i in data.report.issues if i.severity == "warning"]
    return errors + warnings


def _quality_badge(data: Dataset) -> html.Div | html.Button:
    """One line in the sidebar; the full list opens in a window, so the sidebar stays short."""
    issues = _quality_issues(data)
    if not issues:
        return html.Div([html.Span(className="dot-ok"), "Дані без неточностей"], className="sidebar-status")
    level = "error" if any(i.severity == "error" for i in issues) else "warning"
    n = len(issues)
    return html.Button(id="quality-open", type="button", className=f"quality-badge quality-{level}",
                       title="Показати неточності в даних", children=[
                           html.Span("⚠", className="quality-icon", **{"aria-hidden": "true"}),
                           html.Span(f"{n} {_plural(n, 'неточність', 'неточності', 'неточностей')} у\u00a0даних"),
                           html.Span("→", className="quality-arrow"),
                       ])


def _detail_list(details: list[str]):
    if not details:
        return "-"
    shown = [html.Li(d) for d in details[:MAX_DETAILS]]
    if len(details) > MAX_DETAILS:
        shown.append(html.Li(f"і ще {len(details) - MAX_DETAILS}", className="quality-more"))
    return html.Ul(shown, className="quality-details")


def _quality_window(data: Dataset) -> html.Div | None:
    """The window with every error and warning as a table; hidden until the badge is clicked."""
    issues = _quality_issues(data)
    if not issues:
        return None
    errors = sum(i.severity == "error" for i in issues)
    summary = (f"Помилок: {errors}, попереджень: {len(issues) - errors}. "
               + ("Поки помилки не виправлено, частина цифр може бути неправильною."
                  if errors else "Цифри пораховано, але з цими припущеннями."))
    rows = [html.Tr([
        html.Td(html.Span(_SEVERITY_LABELS[i.severity], className=f"quality-tag quality-tag-{i.severity}")),
        html.Td(className="quality-message", children=[
            html.Div(i.message, className="quality-what"),
            html.Div(i.hint, className="quality-hint") if i.hint else None,
        ]),
        html.Td(_detail_list(i.details)),
    ]) for i in issues]
    return html.Div(id="quality-window", className="quality-window d-none", children=[
        html.Div(id="quality-backdrop", className="quality-backdrop"),
        html.Div(className="quality-dialog", role="dialog", **{"aria-labelledby": "quality-title"}, children=[
            html.Button("×", id="quality-close", type="button", className="quality-close", title="Закрити"),
            html.H3("Неточності в даних", id="quality-title", className="quality-title"),
            html.Div(summary, className="quality-summary"),
            html.Div(className="quality-scroll", children=html.Table(className="quality-table", children=[
                html.Thead(html.Tr([html.Th(""), html.Th("Що сталося і що зробити"), html.Th("Деталі")])),
                html.Tbody(rows),
            ])),
        ]),
    ])


def _theme_switch() -> dbc.RadioItems:
    """Warm, light or dark look; remembered in the browser between visits."""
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
    app.layout = html.Div(id="app-root", className=default.css_class, style=default.css_vars(), children=[
        dcc.Location(id="url"),
        sidebar,
        _quality_window(data),
        html.Main(className="content", children=[filter_bar(tx, one_off_names),
                                                 html.Div(id="page", className="page")]),
    ])

    all_categories = sorted(tx.loc[tx["kind"].isin(["income", "expense"]), "category"].dropna().unique())
    all_wallets = sorted(tx["wallet"].unique())

    @app.callback(Output("f-categories", "labels"), Output("f-categories", "className"),
                  Input("f-categories", "value"))
    def categories_state(value):
        return select_state(value, all_categories, "Усі категорії", "Категорії")

    @app.callback(Output("f-wallets", "labels"), Output("f-wallets", "className"),
                  Input("f-wallets", "value"))
    def wallets_state(value):
        return select_state(value, all_wallets, "Усі гаманці", "Гаманці")

    @app.callback(Output("f-labels", "labels"), Output("f-labels", "className"), Input("f-labels", "value"))
    def tags_filter_state(value):
        return tags_state(value)

    @app.callback(Output("app-root", "className"), Output("app-root", "style"), Input("f-theme", "value"))
    def apply_theme(name):
        theme = get_theme(name)
        return theme.css_class, theme.css_vars()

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
            return no_update, no_update
        start, end = resolve_period(preset, last, first)
        return start.date(), end.date()

    @app.callback(Output("filters", "data"),
                  Input("f-preset", "value"), Input("f-dates", "start_date"), Input("f-dates", "end_date"),
                  Input("f-categories", "value"), Input("f-wallets", "value"), Input("f-labels", "value"),
                  Input("f-currency", "value"), Input("f-one-offs", "value"), Input("f-theme", "value"))
    def collect_filters(preset, d_start, d_end, categories, wallets, labels, currency, one_offs, theme):
        start, end = resolve_period("custom" if d_start and d_end else preset, last, first, d_start, d_end)
        return {"start": start.isoformat(), "end": end.isoformat(), "categories": selection(categories, all_categories),
                "wallets": selection(wallets, all_wallets), "labels": list(labels or []),
                "currency": currency, "exclude_one_offs": one_offs == "exclude",
                "first_date": pd.Timestamp(first).isoformat(), "last_date": pd.Timestamp(last).isoformat(),
                "theme": theme or DEFAULT_THEME}

    @app.callback(Output("page", "children"), Input("url", "pathname"))
    def route(path):
        page = PAGES.get(path or "/", PAGES["/"])
        return page.layout()

    if _quality_issues(data):
        @app.callback(Output("quality-window", "className"),
                      Input("quality-open", "n_clicks"), Input("quality-close", "n_clicks"),
                      Input("quality-backdrop", "n_clicks"), prevent_initial_call=True)
        def toggle_quality(*_):
            hidden = "" if ctx.triggered_id == "quality-open" else " d-none"
            return "quality-window" + hidden

    for page in PAGES.values():
        page.register(app, data)
    return app
