"""Building blocks shared by the dashboard pages: chart layout, empty chart, KPI tile, card.

Every helper reads colours and fonts from the active theme (``T``), so it must be
called inside a ``themed`` callback, like the page code that uses it.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import dcc, html

from .fmt import month_ticks
from .theme import T, style_figure

# No plotly toolbar; Ukrainian month names and number format in charts.
GRAPH_CONFIG = {"displayModeBar": False, "locale": "uk"}
# Charts draw no background of their own: the card's CSS colour shows through, so after a
# style switch the background changes at once instead of waiting for the new figure.
TRANSPARENT = "rgba(0,0,0,0)"
# Space between a bar's end and its value label (plotly has no padding for outside text).
GAP = " "


def layout_base(**kw) -> dict:
    """Plotly layout of the compact page charts: theme colours and fonts, no legend, no zoom."""
    base = dict(
        margin=dict(l=8, r=8, t=8, b=8),
        paper_bgcolor=TRANSPARENT,
        plot_bgcolor=TRANSPARENT,
        font=dict(family=T.font, size=12, color=T.text),
        hoverlabel=dict(
            bgcolor=T.surface, bordercolor=T.border, font=dict(color=T.text, family=T.font)
        ),
        showlegend=False,
        dragmode=False,
        separators=", ",
        template="plotly_dark" if T.dark else "plotly_white",
    )
    base.update(kw)
    return base


def empty_figure(message: str, height: int = 200) -> go.Figure:
    """A blank chart with a short message instead of data."""
    fig = go.Figure(
        layout=layout_base(height=height, xaxis=dict(visible=False), yaxis=dict(visible=False))
    )
    fig.add_annotation(text=message, showarrow=False, font=dict(color=T.text_2, size=13))
    return fig


def bar_label_font() -> dict:
    """Value labels next to bars: full text colour, medium weight, so they read on both themes."""
    return dict(color=T.text, size=12, weight=500)


def kpi_card(title: str, value: str, sub, card_id: str, class_name: str = "kpi-card") -> html.Div:
    """A KPI: small title, big value, small explanation."""
    return html.Div(
        className=class_name,
        id=card_id,
        children=[
            html.Div(title, className="kpi-sub"),
            html.Div(value, className="kpi-value"),
            html.Div(sub, className="kpi-sub"),
        ],
    )


def kpi_tile(title: str, value: str, sub, tile_id: str) -> dbc.Col:
    """One of three KPI tiles in a row (a ``kpi_card`` in a grid column)."""
    return dbc.Col(md=4, children=kpi_card(title, value, sub, tile_id))


def delta(
    text: str, good: bool | None, up: bool | None, base_class: str, state_class: str
) -> html.Span:
    """A change next to a KPI. Colour says better/worse, the arrow says the direction,
    so colour is never the only signal. Classes: ``{base_class} {state_class}-good|bad|neutral``."""
    state = {True: "good", False: "bad", None: "neutral"}[good]
    arrow = {True: "▲ ", False: "▼ ", None: ""}[up]
    return html.Span(arrow + text, className=f"{base_class} {state_class}-{state}")


def framed(fig: go.Figure, height: int | None) -> go.Figure:
    """The shared chart look (``style_figure``) with room for a title line above the plot."""
    return style_figure(fig, height=height, margin={"l": 10, "r": 10, "t": 30, "b": 10})


def card(page: str, title: str, hint, body) -> html.Div:
    """A titled block of a page; CSS classes start with the page name (``expenses-card``)."""
    return html.Div(
        className=f"{page}-card",
        children=[
            html.Div(
                className=f"{page}-card-head",
                children=[
                    html.H6(title, className="mb-0"),
                    html.Span(hint, className="small text-muted"),
                ],
            ),
            body,
        ],
    )


def month_axis(fig: go.Figure, months, x: list[str]) -> go.Figure:
    """Horizontal month labels on a category x axis (``x`` - the labels the traces use, one per
    month): every month up to a year, quarters up to 3 years, else years (``fmt.month_ticks``)."""
    idx, text = month_ticks(months)
    fig.update_xaxes(tickmode="array", tickvals=[x[i] for i in idx], ticktext=text, tickangle=0)
    return fig


def method_details(text, class_name: str = "") -> html.Details:
    """How a block is calculated, folded under «Як рахується»: the page shows one short line,
    the method is one click away."""
    return html.Details(
        className=f"method-note {class_name}".strip(),
        children=[html.Summary("Як рахується"), html.Div(text, className="method-note-body")],
    )


def placeholder_figure(height: int = 320) -> dict:
    """What a chart shows until its callback answers: nothing at all, at roughly its final height.
    Without it plotly draws a default white plot with axes from -1 to 6 for a moment."""
    hidden = {"visible": False}
    return {
        "data": [],
        "layout": {
            "height": height,
            "paper_bgcolor": TRANSPARENT,
            "plot_bgcolor": TRANSPARENT,
            "xaxis": hidden,
            "yaxis": hidden,
            "margin": {"l": 0, "r": 0, "t": 0, "b": 0},
        },
    }


def graph(graph_id: str, height: int = 320) -> dcc.Graph:
    """A page chart: no toolbar, an empty placeholder until the data comes (see ``placeholder_figure``)."""
    return dcc.Graph(id=graph_id, config=GRAPH_CONFIG, figure=placeholder_figure(height))
