from findash.dashboard.components import card, empty_figure, kpi_tile, layout_base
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
