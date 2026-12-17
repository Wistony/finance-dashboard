import pandas as pd
from conftest import make_settings

from findash.dashboard.app import create_app
from findash.dashboard.filters import resolve_period
from findash.pipeline import build

LAST = pd.Timestamp("2026-12-14")
FIRST = pd.Timestamp("2022-12-01")


def test_preset_last_months_are_whole_months():
    assert resolve_period("3m", LAST, FIRST) == (
        pd.Timestamp("2026-10-01"),
        pd.Timestamp("2026-12-31"),
    )


def test_preset_last_year_and_all():
    assert resolve_period("last_year", LAST, FIRST) == (
        pd.Timestamp("2025-01-01"),
        pd.Timestamp("2025-12-31"),
    )
    assert resolve_period("all", LAST, FIRST)[0] == pd.Timestamp("2022-12-01")


def test_custom_range():
    assert resolve_period("custom", LAST, FIRST, "2024-02-03", "2024-02-10") == (
        pd.Timestamp("2024-02-03"),
        pd.Timestamp("2024-02-10"),
    )


def test_app_builds(tmp_path, basic_rates):
    body = "2024-03-10T12:00:00+00:00,Card,Expense,Food,-5.0,UAH,,,A\n"
    app = create_app(build(make_settings(tmp_path, {"card": body}, basic_rates)))
    assert app.layout is not None


def test_filters_select_rows_and_previous_period(tmp_path, basic_rates):
    from findash.dashboard.filters import Filters

    body = (
        "2024-02-10T12:00:00+00:00,Card,Expense,Food,-5.0,UAH,,,A\n"
        "2024-03-10T12:00:00+00:00,Card,Expense,Food,-7.0,UAH,,,A\n"
        "2024-03-11T12:00:00+00:00,Card,Expense,Taxi,-3.0,UAH,,,A\n"
    )
    tx = build(make_settings(tmp_path, {"card": body}, basic_rates)).transactions
    f = Filters.from_store(
        {
            "start": "2024-03-01",
            "end": "2024-03-31",
            "categories": ["Food"],
            "wallets": [],
            "currency": "uah",
            "exclude_one_offs": False,
        }
    )
    assert f.rows(tx)["amount"].tolist() == [-7.0]
    assert f.previous_rows(tx)["amount"].tolist() == [-5.0]


def test_every_page_follows_the_contract():
    from findash.dashboard.pages import PAGES

    for path, page in PAGES.items():
        assert path.startswith("/") and page.TITLE
        assert callable(page.layout) and callable(page.register)


def test_plural_forms():
    from findash.dashboard.app import _plural

    forms = ("неточність", "неточності", "неточностей")
    assert [_plural(n, *forms) for n in (1, 3, 5, 11, 12, 21, 22, 25, 104, 111)] == [
        "неточність",
        "неточності",
        "неточностей",
        "неточностей",
        "неточностей",
        "неточність",
        "неточності",
        "неточностей",
        "неточності",
        "неточностей",
    ]


def _find(component, id_):
    if getattr(component, "id", None) == id_:
        return component
    children = getattr(component, "children", None)
    for child in children if isinstance(children, list) else [children]:
        if (
            child is not None
            and not isinstance(child, str)
            and (found := _find(child, id_)) is not None
        ):
            return found
    return None


def test_quality_issues_open_in_a_window(tmp_path, basic_rates):
    body = (
        "2024-03-10T12:00:00+00:00,Card,Expense,,-5.0,UAH,,,A\n"
        "2024-03-11T12:00:00+00:00,Card,Expense,Food,-5.0,UAH,,,A\n"
    )
    app = create_app(build(make_settings(tmp_path, {"card": body}, basic_rates)))
    # The sidebar button «Про дані» says how many issues there are; the list opens from its window.
    button = _find(app.layout, "data-open")
    assert (
        "Про дані" in str(button)
        and "неточност" in str(button)
        and "quality-warning" in button.className
    )
    assert _find(_find(app.layout, "data-window"), "data-quality-open") is not None
    window = _find(app.layout, "quality-window")
    assert "d-none" in window.className
    assert _find(window, "quality-close") is not None
    assert "Признач категорію в Spendee" in str(window)  # every issue says what to do


def test_no_quality_window_without_issues(tmp_path, basic_rates):
    body = "2024-03-10T12:00:00+00:00,Card,Expense,Food,-5.0,UAH,,,A\n"
    data = build(make_settings(tmp_path, {"card": body}, basic_rates))
    data.report.issues = [i for i in data.report.issues if i.severity == "info"]
    app = create_app(data)
    assert (
        _find(app.layout, "quality-window") is None
        and _find(app.layout, "data-quality-open") is None
    )
    assert "Дані без неточностей" in str(_find(app.layout, "data-open"))


def test_zero_one_off_months_draw_no_bar():
    from findash.dashboard.pages.overview import monthly_figure

    months = pd.to_datetime(["2024-01-01", "2024-02-01"])
    table = pd.DataFrame(
        {
            "month": months,
            "income": [100.0, 100.0],
            "expense": [50.0, 60.0],
            "one_off": [0.0, 10.0],
            "net": [50.0, 40.0],
        }
    )
    fig = monthly_figure(table, "UAH", None, months[-1])
    bar = next(t for t in fig.data if t.name == "з них разові")
    assert pd.isna(bar.y[0]) and bar.y[1] == 10.0
