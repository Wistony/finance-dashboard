import pandas as pd
import plotly.graph_objects as go

from findash.dashboard.components import (
    card,
    empty_figure,
    kpi_tile,
    layout_base,
    method_details,
    month_axis,
)
from findash.dashboard.theme import CLEAN, use_theme


def test_layout_base_uses_active_theme_and_accepts_overrides():
    with use_theme("clean"):
        base = layout_base(height=300, showlegend=True)
    assert base["font"]["color"] == CLEAN.text and base["hoverlabel"]["bgcolor"] == CLEAN.surface
    assert base["height"] == 300 and base["showlegend"] is True


def test_empty_figure_shows_message_without_axes():
    fig = empty_figure("Немає даних", height=120)
    assert fig.layout.height == 120
    assert fig.layout.annotations[0].text == "Немає даних"
    assert fig.layout.xaxis.visible is False and fig.layout.yaxis.visible is False


def test_card_and_tile_use_page_prefix_and_ids():
    block = card("expenses", "Заголовок", "підказка", "тіло")
    assert block.className == "expenses-card"
    assert block.children[0].className == "expenses-card-head"
    tile = kpi_tile("Витрати", "100 грн", "за місяць", "expenses-kpi-total")
    assert tile.children.id == "expenses-kpi-total"


def test_month_axis_writes_horizontal_labels_on_the_trace_categories():
    months = list(pd.date_range("2026-01-01", periods=12, freq="MS"))
    x = [f"m{i}" for i in range(12)]
    fig = month_axis(go.Figure(go.Bar(x=x, y=[1] * 12)), months, x)
    assert fig.layout.xaxis.tickangle == 0
    assert list(fig.layout.xaxis.tickvals) == x
    assert fig.layout.xaxis.ticktext[0] == "січ<br>2026"


def test_method_details_is_folded_under_one_summary():
    d = method_details("як рахується", "ms-2")
    assert d.className == "method-note ms-2"
    assert d.children[0].children == "Як рахується"
    assert d.children[1].children == "як рахується"
