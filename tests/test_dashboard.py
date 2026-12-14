import pandas as pd

from findash.dashboard.app import create_app
from findash.dashboard.filters import resolve_period
from findash.pipeline import build
from conftest import make_settings

LAST = pd.Timestamp("2026-12-14")
FIRST = pd.Timestamp("2022-12-01")


def test_preset_last_months_are_whole_months():
    assert resolve_period("3m", LAST, FIRST) == (pd.Timestamp("2026-10-01"), pd.Timestamp("2026-12-31"))


def test_preset_last_year_and_all():
    assert resolve_period("last_year", LAST, FIRST) == (pd.Timestamp("2025-01-01"), pd.Timestamp("2025-12-31"))
    assert resolve_period("all", LAST, FIRST)[0] == pd.Timestamp("2022-12-01")


def test_custom_range():
    assert resolve_period("custom", LAST, FIRST, "2024-02-03", "2024-02-10") == \
        (pd.Timestamp("2024-02-03"), pd.Timestamp("2024-02-10"))


def test_app_builds(tmp_path, basic_rates):
    body = "2024-03-10T12:00:00+00:00,Card,Expense,Food,-5.0,UAH,,,A\n"
    app = create_app(build(make_settings(tmp_path, {"card": body}, basic_rates)))
    assert app.layout is not None


def test_filters_select_rows_and_previous_period(tmp_path, basic_rates):
    from findash.dashboard.filters import Filters
    body = ("2024-02-10T12:00:00+00:00,Card,Expense,Food,-5.0,UAH,,,A\n"
            "2024-03-10T12:00:00+00:00,Card,Expense,Food,-7.0,UAH,,,A\n"
            "2024-03-11T12:00:00+00:00,Card,Expense,Taxi,-3.0,UAH,,,A\n")
    tx = build(make_settings(tmp_path, {"card": body}, basic_rates)).transactions
    f = Filters.from_store({"start": "2024-03-01", "end": "2024-03-31", "categories": ["Food"],
                            "wallets": [], "currency": "uah", "exclude_one_offs": False})
    assert f.rows(tx)["amount"].tolist() == [-7.0]
    assert f.previous_rows(tx)["amount"].tolist() == [-5.0]


def test_every_page_follows_the_contract():
    from findash.dashboard.pages import PAGES
    for path, page in PAGES.items():
        assert path.startswith("/") and page.TITLE
        assert callable(page.layout) and callable(page.register)
