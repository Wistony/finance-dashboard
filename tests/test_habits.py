"""Habits & prices: calculations and page figures on synthetic data."""

import pandas as pd
import pytest
from conftest import make_settings

from findash import habits as h
from findash.dashboard.filters import Filters
from findash.dashboard.pages import habits as page
from findash.dashboard.theme import T
from findash.pipeline import build

# Snacks: 2 purchases in Feb (10, 30), 3 in Mar (20, 20, 50). Rent: one in Mar. Rate 40 in Feb, 50 in Mar.
BODY = (
    "2024-02-05T10:00:00+00:00,Card,Expense,Snacks,-10.0,UAH,,,A\n"  # Monday
    "2024-02-10T10:00:00+00:00,Card,Expense,Snacks,-30.0,UAH,,,A\n"  # Saturday
    "2024-03-04T10:00:00+00:00,Card,Expense,Snacks,-20.0,UAH,,,A\n"  # Monday
    "2024-03-09T10:00:00+00:00,Card,Expense,Snacks,-20.0,UAH,,,A\n"  # Saturday
    "2024-03-10T10:00:00+00:00,Card,Expense,Snacks,-50.0,UAH,,,A\n"  # Sunday
    "2024-03-15T10:00:00+00:00,Card,Expense,Rent,-1000.0,UAH,,,A\n"
    "2024-03-20T10:00:00+00:00,Card,Income,Salary,5000.0,UAH,,,A\n"
)
RATES = [
    (f"{d:%d.%m.%Y}", c, (40.0 if d.month == 2 else 50.0) if c == "USD" else 55.0)
    for d in pd.date_range("2024-02-01", "2024-03-31")
    for c in ("USD", "EUR")
]


@pytest.fixture
def rows(tmp_path):
    tx = build(make_settings(tmp_path, {"card": BODY}, RATES)).transactions
    return Filters.from_store(
        {
            "start": "2024-02-01",
            "end": "2024-03-31",
            "categories": [],
            "wallets": [],
            "currency": "uah",
            "exclude_one_offs": False,
        }
    ).rows(tx)


def test_check_by_category(rows):
    t = h.check_by_category(rows, "uah").set_index("category")
    assert list(t.index) == ["Rent", "Snacks"]  # largest average first
    assert t.loc["Snacks", "count"] == 5 and t.loc["Snacks", "mean"] == pytest.approx(26.0)
    assert t.loc["Snacks", "median"] == 20.0


def test_check_stats_ignores_income(rows):
    s = h.check_stats(rows, "uah")
    assert s.count == 6 and s.amount == pytest.approx(1130.0)


def test_count_x_check_by_month(rows):
    t = h.count_x_check(rows, "uah", "M", "Snacks", "2024-02-01", "2024-03-31")
    assert t["count"].tolist() == [2, 3]
    assert t["mean"].tolist() == [20.0, 30.0]
    assert (t["count"] * t["mean"]).tolist() == t["amount"].tolist()
    assert not t["partial"].any()


def test_decomposition_adds_up(rows):
    feb, mar = rows[rows["date"].dt.month == 2], rows[rows["date"].dt.month == 3]
    d = h.decompose(mar, feb, "uah", "Snacks")
    assert d.change == pytest.approx(50.0)  # 40 -> 90
    assert d.count_effect + d.check_effect == pytest.approx(d.change)
    assert d.count_effect == pytest.approx(25.0)  # +1 purchase x average check 25
    assert d.check_effect == pytest.approx(25.0)  # +10 check x average count 2.5


def test_price_index_in_both_currencies(rows):
    t = h.price_index(rows, "M", "Snacks", "2024-02-01", "2024-03-31")
    assert t["median_uah"].tolist() == [20.0, 20.0]
    assert t["index_uah"].tolist() == [100.0, 100.0]
    # Same hryvnia price, but the dollar got dearer (40 -> 50): in dollars the check fell by 20 %.
    assert t["index_usd"].tolist() == pytest.approx([100.0, 80.0])
    assert t["is_base"].tolist() == [True, False]


def test_price_index_drops_mostly_missing_period_and_bases_on_whole_one(rows):
    t = h.price_index(rows, "M", "Snacks", "2024-02-25", "2024-03-31")  # February: 5 of 29 days
    assert [str(p) for p in t["period"]] == ["2024-03"]
    t = h.price_index(rows, "M", "Snacks", "2024-02-01", "2024-03-20")  # March cut, but over half
    assert t["partial"].tolist() == [False, True] and t["is_base"].tolist() == [True, False]


def test_by_weekday_has_all_days(rows):
    t = h.by_weekday(rows, "uah", "Snacks")
    assert len(t) == 7 and t["day"].tolist()[0] == "Пн"
    assert t.set_index("day").loc["Сб", "count"] == 2
    assert t["share"].sum() == pytest.approx(1.0)
    assert t.set_index("day").loc["Вт", "count"] == 0


def test_period_freq():
    assert h.period_freq("2023-01-01", "2024-12-31") == "Y"
    assert h.period_freq("2024-01-01", "2024-12-31") == "Q"
    assert h.period_freq("2024-01-01", "2024-03-31") == "M"


def test_pick_category_prefers_click_then_current_then_default():
    opts = page.category_options(
        pd.DataFrame({"kind": ["expense"] * 2, "category": ["Food & Drink", "Rent"]})
    )
    assert opts[0]["value"] == page.ALL
    assert page.pick_category(opts, "Rent", "Food & Drink") == "Food & Drink"
    assert page.pick_category(opts, "Rent") == "Rent"
    assert page.pick_category(opts, "Gone") == "Food & Drink"
    assert page.pick_category(opts[:1], None) == page.ALL


def test_figures_render_and_highlight(rows):
    bars = page.check_bars(h.check_by_category(rows, "uah"), "uah", selected="Snacks").data[0]
    assert dict(zip(bars.y, bars.marker.color)) == {"Snacks": T.expense, "Rent": T.muted}
    cc = page.count_check_figure(
        h.count_x_check(rows, "uah", "M", "Snacks", "2024-02-01", "2024-03-31"), "uah"
    )
    assert [t.type for t in cc.data] == ["bar", "scatter"]
    prices = page.prices_figure(h.price_index(rows, "M", "Snacks", "2024-02-01", "2024-03-31"))
    assert len(prices.data) == 2
    week = page.weekday_figure(h.by_weekday(rows, "uah", "Snacks"), "uah").data[0]
    assert week.marker.color[6] == T.expense  # Sunday: the biggest day


def test_empty_selection_does_not_crash(rows):
    none = rows.iloc[0:0]
    assert page.count_check_figure(h.count_x_check(none, "uah", "M"), "uah").layout.annotations
    assert page.prices_figure(h.price_index(none, "M")).layout.annotations
    assert page.weekday_figure(h.by_weekday(none, "uah"), "uah").layout.annotations
    assert page.check_bars(h.check_by_category(none, "uah"), "uah").layout.annotations
    page.kpi_tiles(h.check_stats(none, "uah"), None, None, "uah")


def test_global_category_filter_does_not_narrow_habits():
    store = {
        "start": "2024-01-01",
        "end": "2024-12-31",
        "categories": ["Rent"],
        "wallets": ["mono"],
        "currency": "uah",
    }
    f = page._filters(store)
    assert f.categories == () and f.wallets == ("mono",)
    assert {"categories"} == page.IGNORED_FILTERS
