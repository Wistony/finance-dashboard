import plotly.graph_objects as go

from findash.dashboard.theme import T, money_axis, nice_ticks, style_figure


def test_nice_ticks_are_round_and_include_zero():
    ticks = nice_ticks(-75_000, 225_000)
    assert 0 in ticks
    assert ticks[0] <= -75_000 and ticks[-1] >= 225_000
    steps = {round(b - a, 6) for a, b in zip(ticks, ticks[1:])}
    assert steps == {50_000}


def test_nice_ticks_for_positive_and_empty_ranges():
    assert nice_ticks(0, 2_300)[:3] == [0, 500, 1000]
    assert nice_ticks(0, 0) == [0.0]


def test_money_axis_uses_short_labels():
    fig = money_axis(go.Figure(), 0, 200_000, "uah")
    text = list(fig.layout.yaxis.ticktext)
    assert text[0] == "0 грн"
    assert "тис." in text[-1]
    usd = money_axis(go.Figure(), 0, 5_000, "usd")
    assert list(usd.layout.yaxis.ticktext)[-1].startswith("$")


def test_css_vars_cover_every_colour_token():
    css = T.css_vars()
    for key in (
        "--bg",
        "--surface",
        "--text",
        "--text-2",
        "--income",
        "--expense",
        "--good",
        "--bad",
        "--grid",
    ):
        assert css[key].startswith("#"), key


def test_sequential_ramp_goes_from_surface_tone_to_dark():
    ramp = T.sequential()
    assert len(ramp) == 8 and ramp[0] == T.surface_2

    def lum(h):
        return sum(int(h[i : i + 2], 16) for i in (1, 3, 5))

    assert all(lum(a) > lum(b) for a, b in zip(ramp, ramp[1:]))


def test_style_figure_applies_theme():
    fig = style_figure(go.Figure(), height=200)
    assert fig.layout.font.color == T.text
    assert fig.layout.hoverlabel.bgcolor == T.surface
    assert fig.layout.height == 200


def test_use_theme_switches_and_restores():
    from findash.dashboard.theme import CLEAN, EDITORIAL, use_theme

    assert T.name == "editorial"
    with use_theme("clean"):
        assert T.surface == CLEAN.surface
        assert style_figure(go.Figure()).layout.hoverlabel.bgcolor == CLEAN.surface
    assert T.surface == EDITORIAL.surface


def test_unknown_theme_falls_back_to_default():
    from findash.dashboard.theme import use_theme

    with use_theme("no-such-theme"):
        assert T.name == "editorial"
    with use_theme(None):
        assert T.name == "editorial"


def test_themed_callback_reads_theme_from_store():
    from findash.dashboard.theme import themed

    @themed
    def callback(store, extra):
        return T.name, extra

    assert callback({"theme": "clean"}, 1) == ("clean", 1)
    assert callback(None, 2) == ("editorial", 2)


def test_all_themes_have_valid_tokens():
    from findash.dashboard.theme import THEMES

    for theme in THEMES.values():
        for key, value in theme.css_vars().items():
            if key not in (
                "--font",
                "--heading-font",
                "--num-font",
                "--radius",
                "--card-border",
                "--card-shadow",
            ):
                assert value.startswith("#") and len(value) == 7, (theme.name, key)


def _contrast(a: str, b: str) -> float:
    def lum(h):
        c = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_dark_theme_contrast():
    from findash.dashboard.theme import DUSK

    assert DUSK.dark
    for bg in (DUSK.surface, DUSK.bg):
        assert _contrast(DUSK.text, bg) >= 4.5
        assert _contrast(DUSK.text_2, bg) >= 4.5
        for colour in (DUSK.income, DUSK.expense, DUSK.good, DUSK.bad):
            assert _contrast(colour, bg) >= 3
    assert _contrast(DUSK.text_2, DUSK.surface_2) >= 4.5


def test_css_class_uses_layout_family():
    from findash.dashboard.theme import CLEAN, DUSK, EDITORIAL

    assert EDITORIAL.css_class == "app theme-editorial"
    assert CLEAN.css_class == "app theme-clean"
    assert DUSK.css_class == "app theme-clean theme-dusk theme-dark"


def test_dark_theme_charts():
    import plotly.graph_objects as go

    from findash.dashboard.theme import style_figure, use_theme

    with use_theme("dusk"):
        fig = style_figure(go.Figure())
    assert fig.layout.hoverlabel.bgcolor == "#222a40"


def test_charts_have_no_background_of_their_own():
    """The card's CSS colour shows through, so a style switch changes it at once."""
    from findash.dashboard.components import layout_base

    fig = style_figure(go.Figure())
    assert fig.layout.paper_bgcolor == fig.layout.plot_bgcolor == "rgba(0,0,0,0)"
    assert layout_base()["paper_bgcolor"] == "rgba(0,0,0,0)"


def test_every_page_chart_starts_with_an_empty_placeholder():
    """Before its callback answers a chart is blank (no default plotly axes) and close to its final height."""
    from dash import dcc

    from findash.dashboard.pages import PAGES

    def graphs(node):
        if isinstance(node, dcc.Graph):
            yield node
        children = getattr(node, "children", None)
        for child in children if isinstance(children, (list, tuple)) else [children]:
            if child is not None and hasattr(child, "to_plotly_json"):
                yield from graphs(child)

    found = [g for page in PAGES.values() for g in graphs(page.layout())]
    assert len(found) >= 20
    for g in found:
        layout = g.figure["layout"]
        assert g.figure["data"] == [], g.id
        assert layout["xaxis"]["visible"] is False and layout["yaxis"]["visible"] is False, g.id
        assert layout["paper_bgcolor"] == "rgba(0,0,0,0)", g.id
        assert layout["height"] >= 80, g.id


def test_glass_themes_classes():
    """Glass themes reuse the clean layout and add .theme-glass (assets/50-glass.css)."""
    from findash.dashboard.theme import GLASS, GLASS_DARK, THEME_LABELS, THEMES

    assert GLASS.css_class == "app theme-clean theme-glass"
    assert GLASS_DARK.css_class == "app theme-clean theme-glass-dark theme-glass theme-dark"
    assert set(THEME_LABELS) == set(THEMES)


def test_glass_themes_contrast():
    """Cards are translucent; ``surface`` is what a card looks like over the backdrop."""
    from findash.dashboard.theme import GLASS, GLASS_DARK

    for theme in (GLASS, GLASS_DARK):
        for bg in (theme.surface, theme.bg):
            assert _contrast(theme.text, bg) >= 4.5, theme.name
            assert _contrast(theme.text_2, bg) >= 4.5, theme.name
            for colour in (theme.income, theme.expense, theme.good, theme.bad):
                assert _contrast(colour, bg) >= 3, (theme.name, colour)


def test_glass_css_has_fallbacks():
    """Without backdrop blur or with reduced transparency the cards turn solid."""
    from pathlib import Path

    import findash.dashboard

    css = (Path(findash.dashboard.__file__).parent / "assets" / "50-glass.css").read_text("utf-8")
    assert "prefers-reduced-transparency" in css
    assert "@supports not" in css
