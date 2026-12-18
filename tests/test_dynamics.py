"""Dynamics page and its calculations on small synthetic data (no personal data)."""

import pandas as pd
import pytest
from conftest import make_settings

from findash import dynamics as dyn
from findash.dashboard.pages import dynamics as page
from findash.metrics import income_expense
from findash.pipeline import build


def _rates(start="2022-01-01", end="2024-12-31"):
    days = pd.date_range(start, end, freq="D").strftime("%d.%m.%Y")
    return [(d, "USD", 40.0) for d in days] + [(d, "EUR", 44.0) for d in days]


def _body(start="2022-01", months=36, income=1000.0, expense=600.0, grow=0.0):
    """Every month: one income and one expense; expenses grow by ``grow`` per month."""
    lines = []
    for i, m in enumerate(pd.date_range(start, periods=months, freq="MS")):
        lines.append(f"{m:%Y-%m}-05T10:00:00+00:00,Card,Income,Salary,{income},UAH,,,A\n")
        lines.append(
            f"{m:%Y-%m}-10T10:00:00+00:00,Card,Expense,Food,-{expense + grow * i},UAH,,,A\n"
        )
    return "".join(lines)


def _tx(tmp_path, body):
    return build(make_settings(tmp_path, {"card": body}, _rates())).transactions


def test_last_full_month():
    assert dyn.last_full_month("2024-12-14") == pd.Timestamp("2024-11-01")
    assert dyn.last_full_month("2024-11-30") == pd.Timestamp("2024-11-01")


def test_cumulative_net_is_a_running_total(tmp_path):
    rows = income_expense(_tx(tmp_path, _body(months=3, income=100.0, expense=150.0)))
    cum = dyn.cumulative_net(rows, "uah")
    assert cum["cumulative"].tolist() == [-50.0, -100.0, -150.0]
    s = dyn.cumulative_summary(cum)
    assert (s.end, s.peak, s.negative_months) == (-150.0, -50.0, 3)


def test_rolling_12m_needs_a_full_window_and_skips_the_partial_month(tmp_path):
    rows = income_expense(_tx(tmp_path, _body(months=26, grow=10.0)))
    roll = dyn.rolling_12m(rows, "uah", "2024-02-14")  # Feb 2024 is partial
    assert roll["month"].iloc[0] == pd.Timestamp("2022-12-01")
    assert roll["month"].iloc[-1] == pd.Timestamp("2024-01-01")
    first = roll.iloc[0]
    assert first["income"] == 12000.0
    assert first["expense"] == pytest.approx(sum(600 + 10 * i for i in range(12)))
    assert first["savings_rate"] == pytest.approx(1 - first["expense"] / 12000.0)
    # growth only once there is a window a year earlier
    assert roll["expense_growth"].iloc[:12].isna().all()
    last = roll.iloc[-1]
    # Feb 2023-Jan 2024 vs Feb 2022-Jan 2023
    expected = (
        sum(600 + 10 * i for i in range(13, 25)) / sum(600 + 10 * i for i in range(1, 13)) - 1
    )
    assert last["expense_growth"] == pytest.approx(expected)
    assert last["income_growth"] == pytest.approx(0.0)


def test_year_over_year_compares_the_same_span(tmp_path):
    rows = income_expense(_tx(tmp_path, _body(start="2022-01", months=35)))  # data to Nov 2024
    yoy = dyn.year_over_year(rows, "uah", [2022, 2023, 2024], "2024-11-07", "2022-01-01")
    # 01.01-07.11: 11 incomes (5th of each month), 10 expenses (10th of each month)
    assert yoy["income"].tolist() == [11000.0] * 3
    assert yoy["expense"].tolist() == [6000.0] * 3
    assert yoy["income_growth"].isna().iloc[0] and yoy["income_growth"].iloc[1] == pytest.approx(
        0.0
    )


def test_year_over_year_skips_years_the_data_starts_inside(tmp_path):
    rows = income_expense(_tx(tmp_path, _body(start="2022-06", months=20)))
    yoy = dyn.year_over_year(rows, "uah", [2022, 2023], "2023-12-31", "2022-06-05")
    assert yoy["year"].tolist() == [2023]


def test_seasonality_index_and_partial_month(tmp_path):
    body = _body(start="2023-01", months=12) + _body(start="2024-01", months=3)
    body += "2023-08-20T10:00:00+00:00,Card,Expense,Food,-600.0,UAH,,,A\n"  # August costs double
    rows = income_expense(_tx(tmp_path, body))
    s = dyn.seasonality(rows, "uah", [2023, 2024], "2023-01-01", "2024-03-14")
    assert s.complete_years == [2023]
    assert s.index.loc[2023, 8] == pytest.approx(1200 / (600 * 13 / 12))
    assert (2024, 3) in s.partial and pd.isna(s.index.loc[2024, 3])  # partial month: amount only
    assert s.expense.loc[2024, 3] == 600.0
    assert pd.isna(s.index.loc[2024, 1])  # too few months in 2024 for an average


def test_biggest_changes_split_up_and_down(tmp_path):
    body = (
        "2023-03-01T10:00:00+00:00,Card,Expense,Food,-100.0,UAH,,,A\n"
        "2023-03-01T10:00:00+00:00,Card,Expense,Taxi,-300.0,UAH,,,A\n"
        "2024-03-01T10:00:00+00:00,Card,Expense,Food,-400.0,UAH,,,A\n"
        "2024-03-01T10:00:00+00:00,Card,Expense,Taxi,-100.0,UAH,,,A\n"
        "2024-03-01T10:00:00+00:00,Card,Expense,Books,-50.0,UAH,,,A\n"
        "2023-12-01T10:00:00+00:00,Card,Expense,Books,-999.0,UAH,,,A\n"
    )  # after the span, ignored
    ch = dyn.biggest_changes(income_expense(_tx(tmp_path, body)), "uah", 2024, "2024-06-30")
    assert ch["category"].tolist() == ["Food", "Books", "Taxi"]
    assert ch["change"].tolist() == [300.0, 50.0, -200.0]


def _store(start, end, last, **kw):
    return {
        "start": start,
        "end": end,
        "categories": [],
        "wallets": [],
        "currency": "uah",
        "exclude_one_offs": False,
        "last_date": last,
        **kw,
    }


def test_page_renders_and_respects_currency(tmp_path):
    tx = _tx(tmp_path, _body(months=35, grow=5.0))
    out_uah = page.render(_store("2022-01-01", "2024-12-31", "2024-11-30"), tx)
    out_usd = page.render(_store("2022-01-01", "2024-12-31", "2024-11-30", currency="usd"), tx)
    assert len(out_uah) == 18
    assert "грн" in out_uah[2] and "$" in out_usd[2]


def test_page_with_expense_categories_only(tmp_path):
    tx = _tx(tmp_path, _body(months=35))
    out = page.render(_store("2024-01-01", "2024-12-31", "2024-11-30", categories=["Food"]), tx)
    assert "лише витрати" in out[0][0].children


def test_page_with_no_data_in_period(tmp_path):
    tx = _tx(tmp_path, _body(months=3))
    out = page.render(_store("2024-06-01", "2024-06-30", "2022-03-31"), tx)
    assert out[2] == "Накопичене нетто"
