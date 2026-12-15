"""Building blocks shared by the dashboard pages: chart layout, empty chart, KPI tile, card.

Every helper reads colours and fonts from the active theme (``T``), so it must be
called inside a ``themed`` callback, like the page code that uses it.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import html

from .theme import T, style_figure

# No plotly toolbar; Ukrainian month names and number format in charts.
GRAPH_CONFIG = {"displayModeBar": False, "locale": "uk"}
# Space between a bar's end and its value label (plotly has no padding for outside text).
GAP = " "


def layout_base(**kw) -> dict:
    """Plotly layout of the compact page charts: theme colours and fonts, no legend, no zoom."""
    base = dict(margin=dict(l=8, r=8, t=8, b=8), paper_bgcolor=T.surface, plot_bgcolor=T.surface,
                font=dict(family=T.font, size=12, color=T.text),
                hoverlabel=dict(bgcolor=T.surface, bordercolor=T.border, font=dict(color=T.text, family=T.font)),
                showlegend=False, dragmode=False, separators=", ",
                template="plotly_dark" if T.dark else "plotly_white")
    base.update(kw)
    return base


def empty_figure(message: str, height: int = 200) -> go.Figure:
    """A blank chart with a short message instead of data."""
    fig = go.Figure(layout=layout_base(height=height, xaxis=dict(visible=False), yaxis=dict(visible=False)))
    fig.add_annotation(text=message, showarrow=False, font=dict(color=T.text_2, size=13))
    return fig


def bar_label_font() -> dict:
    """Value labels next to bars: full text colour, medium weight, so they read on both themes."""
    return dict(color=T.text, size=12, weight=500)


def kpi_card(title: str, value: str, sub, card_id: str, class_name: str = "kpi-card") -> html.Div:
    """A KPI: small title, big value, small explanation."""
    return html.Div(className=class_name, id=card_id, children=[
        html.Div(title, className="kpi-sub"), html.Div(value, className="kpi-value"),
        html.Div(sub, className="kpi-sub")])


def kpi_tile(title: str, value: str, sub, tile_id: str) -> dbc.Col:
    """One of three KPI tiles in a row (a ``kpi_card`` in a grid column)."""
    return dbc.Col(md=4, children=kpi_card(title, value, sub, tile_id))


def delta(text: str, good: bool | None, up: bool | None, base_class: str, state_class: str) -> html.Span:
    """A change next to a KPI. Colour says better/worse, the arrow says the direction,
    so colour is never the only signal. Classes: ``{base_class} {state_class}-good|bad|neutral``."""
    state = {True: "good", False: "bad", None: "neutral"}[good]
    arrow = {True: "▲ ", False: "▼ ", None: ""}[up]
    return html.Span(arrow + text, className=f"{base_class} {state_class}-{state}")


def framed(fig: go.Figure, height: int) -> go.Figure:
    """The shared chart look (``style_figure``) with room for a title line above the plot."""
    return style_figure(fig, height=height, margin={"l": 10, "r": 10, "t": 30, "b": 10})


def card(page: str, title: str, hint, body) -> html.Div:
    """A titled block of a page; CSS classes start with the page name (``expenses-card``)."""
    return html.Div(className=f"{page}-card", children=[
        html.Div(className=f"{page}-card-head", children=[html.H6(title, className="mb-0"),
                                                         html.Span(hint, className="small text-muted")]),
        body,
    ])
