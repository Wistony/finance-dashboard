"""Design tokens: one place for colours, fonts and chart styling.

Five themes, switchable at runtime: "editorial" (default), "clean", the dark "dusk" and two
"liquid glass" ones, "glass" and "glass-dark". The CSS reads the same tokens as CSS variables
(set on the app's root element), so a chart and the card around it never disagree.

``T`` always points at the active theme. A callback picks it with
``use_theme(name)``; it is a context variable, so parallel requests with
different themes don't mix. Plotly can't read CSS
variables, so charts take colours from ``T`` directly.

Series colours were checked with the dataviz palette validator (lightness band,
chroma, colour-blind separation, contrast) against the theme's surface.
"""

from __future__ import annotations

import contextvars
import functools
import math
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

import plotly.graph_objects as go

from .fmt import money


def _mix(a: str, b: str, t: float) -> str:
    """Blend two hex colours: t=0 -> a, t=1 -> b."""
    ca = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ca, cb))


def soft_bar(color: str, surface: str) -> dict:
    """Marker of a bar: pale fill, thin outline in the series colour, rounded corners."""
    return {
        "color": _mix(color, surface, 0.28),
        "line": {"color": color, "width": 1.6},
        "cornerradius": 6,
    }


@dataclass(frozen=True)
class Theme:
    name: str
    dark: bool
    # surfaces and text
    bg: str
    surface: str
    surface_2: str  # hover, track, inactive segment
    border: str
    text: str
    text_2: str
    grid: str
    axis: str
    # meaning
    income: str
    expense: str
    accent: str  # active nav item, selected segment
    accent_text: str  # text on top of accent
    good: str  # better than before (KPI deltas)
    bad: str  # worse than before
    less: str  # diverging: spent less than before (same hue as `good`, never the income colour)
    more: str  # diverging: spent more than before
    # type and shape
    font: str
    heading_font: str
    radius: int
    card_border: bool
    card_shadow: str
    extra_css: dict = field(default_factory=dict)
    look: str = ""  # CSS layout family (editorial / clean); defaults to the name
    glass: bool = False  # frosted translucent surfaces over a colourful backdrop (CSS .theme-glass)

    @property
    def css_class(self) -> str:
        base = self.look or self.name
        classes = ["app", f"theme-{base}", f"theme-{self.name}"]
        if self.glass:
            classes.append("theme-glass")
        if self.dark:
            classes.append("theme-dark")
        return " ".join(dict.fromkeys(classes))

    @property
    def one_off(self) -> str:
        return _mix(self.expense, self.surface, 0.4 if self.dark else 0.55)

    @property
    def muted(self) -> str:
        """An unselected bar: the series hue pushed towards the surface. On a dark surface that
        mix turns muddy brown, so a dark theme uses a quiet grey instead."""
        if self.dark:
            return _mix(self.text_2, self.surface, 0.5)
        return _mix(self.expense, self.surface, 0.68)

    @property
    def net(self) -> str:
        """The net line: graphite between the main and secondary text colours - clearly
        visible over the bars, but softer than pure text black."""
        return _mix(self.text, self.text_2, 0.4)

    def sequential(self, steps: int = 8) -> list[str]:
        """One hue (expenses), surface -> full -> darker, for magnitude (heat map)."""
        far = _mix(self.expense, "#000000" if not self.dark else "#ffffff", 0.35)
        out = []
        for i in range(steps):
            t = i / (steps - 1)
            out.append(
                _mix(self.surface_2, self.expense, t / 0.7)
                if t <= 0.7
                else _mix(self.expense, far, (t - 0.7) / 0.3)
            )
        return out

    def css_vars(self) -> dict:
        v = {
            "--bg": self.bg,
            "--surface": self.surface,
            "--surface-2": self.surface_2,
            "--border": self.border,
            "--grid": self.grid,
            "--text": self.text,
            "--text-2": self.text_2,
            "--income": self.income,
            "--expense": self.expense,
            "--accent": self.accent,
            "--accent-text": self.accent_text,
            "--good": self.good,
            "--bad": self.bad,
            "--less": self.less,
            "--more": self.more,
            "--muted": self.muted,
            "--font": self.font,
            "--heading-font": self.heading_font,
            "--radius": f"{self.radius}px",
            "--card-border": f"1px solid {self.border}"
            if self.card_border
            else "1px solid transparent",
            "--card-shadow": self.card_shadow,
        }
        v.update(self.extra_css)
        return v


# Warm editorial: cream paper, serif headings and numbers, navy income / terracotta expenses,
# hairline rules instead of boxed cards. Series colours pass the dataviz palette validator
# against the cream surface (lightness band, chroma, colour-blind separation, 3:1 contrast).
EDITORIAL = Theme(
    name="editorial",
    dark=False,
    bg="#fbf8f3",
    surface="#fbf8f3",
    surface_2="#f1ece3",
    border="#ddd5c8",
    text="#1c1917",
    text_2="#6b625a",
    grid="#ebe5da",
    axis="#c9bfb0",
    income="#2a64a6",
    expense="#cf5f3a",
    accent="#1c1917",
    accent_text="#fbf8f3",
    good="#2f7d32",
    bad="#b3361b",
    less="#2f7d32",
    more="#cf5f3a",
    font="'Inter', system-ui, 'Segoe UI', sans-serif",
    heading_font="'Source Serif 4', Georgia, 'Times New Roman', serif",
    radius=0,
    card_border=False,
    card_shadow="none",
    extra_css={"--num-font": "'Source Serif 4', Georgia, serif"},
)

# Clean light: white cards floating on cool grey, Inter everywhere, teal income / orange expenses.
CLEAN = Theme(
    name="clean",
    dark=False,
    bg="#f4f5f7",
    surface="#ffffff",
    surface_2="#f0f2f5",
    border="#e6e8ec",
    text="#101828",
    text_2="#667085",
    grid="#eef0f3",
    axis="#d0d5dd",
    income="#0c9a8a",
    expense="#e8590c",
    accent="#101828",
    accent_text="#ffffff",
    good="#067647",
    bad="#d92d20",
    less="#067647",
    more="#e8590c",
    font="'Inter', system-ui, 'Segoe UI', sans-serif",
    heading_font="'Inter', system-ui, sans-serif",
    radius=14,
    card_border=False,
    card_shadow="0 1px 2px rgba(16,24,40,.05), 0 4px 16px rgba(16,24,40,.04)",
)

# Dusk: a dark theme that isn't black - deep navy surfaces, the clean layout (cards), blue income /
# amber expenses (a colour-blind safe pair). Contrast on the card surface: text 11.9:1, secondary
# text 5.8:1, income 5.7:1, expense 6.7:1.
DUSK = Theme(
    name="dusk",
    dark=True,
    look="clean",
    bg="#1a2033",
    surface="#222a40",
    surface_2="#2b3550",
    border="#36405c",
    text="#e6eaf5",
    text_2="#9aa5c0",
    grid="#2c3550",
    axis="#48537a",
    income="#5aa9f5",
    expense="#f0a04b",
    accent="#e6eaf5",
    accent_text="#1a2033",
    good="#5cc98a",
    bad="#f27b6b",
    less="#5cc98a",
    more="#f0a04b",
    font="'Inter', system-ui, 'Segoe UI', sans-serif",
    heading_font="'Inter', system-ui, sans-serif",
    radius=14,
    card_border=True,
    card_shadow="0 2px 10px rgba(0,0,0,.25)",
)

# Glass: Apple-style "liquid glass" - frosted translucent cards over a soft colourful backdrop
# (assets/50-glass.css). Charts keep the clean / dusk series colours. Cards are translucent, so
# ``surface`` here is the colour a card ends up looking like over the backdrop: chart fills and
# colour mixes are computed against it, and contrast is checked against it.
GLASS = replace(
    CLEAN,
    name="glass",
    look="clean",
    glass=True,
    bg="#eef1f7",
    surface="#f7f8fc",
    surface_2="#e9edf5",
    border="#dde2ec",
    text_2="#4f586c",  # darker than clean's: it also sits on the coloured backdrop (>= 4.4:1 there)
    grid="#e6e9f0",
    radius=22,
    card_border=True,
)

# Dark glass: the dusk palette on smoked glass over a navy / violet / teal backdrop.
GLASS_DARK = replace(
    DUSK,
    name="glass-dark",
    glass=True,
    bg="#121829",
    surface="#1f2740",
    surface_2="#2a3350",
    border="#343e5c",
    text_2="#a7b1ca",  # lighter than dusk's, for the same reason
    grid="#2a3350",
    radius=22,
)

THEMES = {
    "editorial": EDITORIAL,
    "clean": CLEAN,
    "dusk": DUSK,
    "glass": GLASS,
    "glass-dark": GLASS_DARK,
}
THEME_LABELS = {
    "editorial": "Теплий",
    "clean": "Світлий",
    "dusk": "Темний",
    "glass": "Скло",
    "glass-dark": "Темне скло",
}
DEFAULT_THEME = "editorial"

_active: contextvars.ContextVar[Theme] = contextvars.ContextVar("findash_theme", default=EDITORIAL)


def get_theme(name: str | None) -> Theme:
    return THEMES.get(name or DEFAULT_THEME, THEMES[DEFAULT_THEME])


@contextmanager
def use_theme(name: str | None):
    """Make ``T`` point at the named theme for the code inside the ``with`` block."""
    token = _active.set(get_theme(name))
    try:
        yield _active.get()
    finally:
        _active.reset(token)


class _ActiveTheme:
    """Attribute access goes to the theme that is active right now."""

    def __getattr__(self, name):
        return getattr(_active.get(), name)


T = _ActiveTheme()


def style_figure(fig: go.Figure, **layout) -> go.Figure:
    """The shared chart look: theme fonts and colours, recessive grid, unified hover label."""
    fig.update_layout(
        template="plotly_dark" if T.dark else "plotly_white",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",  # the card's CSS colour shows through
        font={"family": T.font, "size": 12, "color": T.text},
        hoverlabel={
            "bgcolor": T.surface,
            "bordercolor": T.border,
            "font": {"color": T.text, "family": T.font},
        },
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "left",
            "x": 0,
            "font": {"color": T.text_2},
        },
        separators=", ",
        dragmode=False,
    )
    fig.update_xaxes(
        showgrid=False, linecolor=T.axis, tickfont={"color": T.text_2}, zerolinecolor=T.axis
    )
    fig.update_yaxes(
        gridcolor=T.grid, zerolinecolor=T.axis, tickfont={"color": T.text_2}, linecolor=T.axis
    )
    if layout:
        fig.update_layout(**layout)
    return fig


def nice_ticks(low: float, high: float, count: int = 6) -> list[float]:
    """Round tick values (1, 2, 2.5, 5 x 10^n) covering [low, high], always including 0."""
    low, high = min(low, 0.0), max(high, 0.0)
    span = high - low
    if span <= 0:
        return [0.0]
    raw = span / count
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    start = math.floor(low / step) * step
    ticks, v = [], start
    while v <= high + step * 0.5:
        ticks.append(round(v, 10))
        v += step
    return ticks


def money_axis(
    fig: go.Figure, low: float, high: float, currency: str, axis: str = "y"
) -> go.Figure:
    """Short money ticks ("200 тис. грн", "$5 тис.") instead of "200 000 грн" on every line."""
    ticks = nice_ticks(low, high)
    text = [
        money(v, currency, compact=True) if abs(v) >= 10_000 else money(v, currency) for v in ticks
    ]
    getattr(fig, f"update_{axis}axes")(tickmode="array", tickvals=ticks, ticktext=text)
    return fig


def themed(callback):
    """Run a Dash callback whose first argument is the filters store under the theme stored in it."""

    @functools.wraps(callback)
    def wrapper(store, *args):
        with use_theme((store or {}).get("theme")):
            return callback(store, *args)

    return wrapper
