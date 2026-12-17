"""Overview page on small synthetic data (no personal data)."""

import pandas as pd
import pytest
from conftest import make_settings

from findash.dashboard.filters import Filters
from findash.dashboard.pages import overview as ov
from findash.pipeline import build


def _rates(start="2024-01-01", end="2024-12-31", usd=40.0, eur=44.0):
    days = pd.date_range(start, end, freq="D").strftime("%d.%m.%Y")
    return [(d, "USD", usd) for d in days] + [(d, "EUR", eur) for d in days]


def _tx(tmp_path, body):
    return build(make_settings(tmp_path, {"card": body}, _rates())).transactions


def _store(start, end, last, currency="uah", exclude_one_offs=False):
    return {
        "start": start,
        "end": end,
        "categories": [],
        "wallets": [],
        "currency": currency,
        "exclude_one_offs": exclude_one_offs,
        "last_date": last,
    }


BODY = (
    "2024-10-05T10:00:00+00:00,Card,Income,Salary,1000.0,UAH,,,A\n"
    "2024-10-06T10:00:00+00:00,Card,Expense,Food,-400.0,UAH,,,A\n"
    "2024-11-05T10:00:00+00:00,Card,Income,Salary,1000.0,UAH,,,A\n"
    "2024-11-06T10:00:00+00:00,Card,Expense,Food,-300.0,UAH,,,A\n"
    "2024-11-25T10:00:00+00:00,Card,Expense,Food,-500.0,UAH,,,A\n"
    "2024-12-05T10:00:00+00:00,Card,Income,Salary,800.0,UAH,,,A\n"
    "2024-12-06T10:00:00+00:00,Card,Expense,Food,-200.0,UAH,,,A\n"
    "2024-12-07T10:00:00+00:00,Card,Expense,Renovation,-1000.0,UAH,,,A\n"
)


def test_partial_period_is_compared_with_the_same_days(tmp_path):
    tx = _tx(tmp_path, BODY)
    f = Filters.from_store(_store("2024-12-01", "2024-12-31", "2024-12-10"))
    c = ov.compare(f, tx, pd.Timestamp("2024-12-10"))
    assert c.partial_to == pd.Timestamp("2024-12-10")
    assert (c.prev_start, c.prev_end) == (pd.Timestamp("2024-11-01"), pd.Timestamp("2024-11-10"))
    # 25.11 is after the cut, so only 300 of November's expenses count
    assert (c.previous.income, c.previous.expense) == (1000.0, 300.0)
    assert (c.current.income, c.current.expense) == (800.0, 1200.0)


def test_whole_period_is_compared_with_whole_previous_period(tmp_path):
    tx = _tx(tmp_path, BODY)
    f = Filters.from_store(_store("2024-11-01", "2024-11-30", "2024-12-10"))
    c = ov.compare(f, tx, pd.Timestamp("2024-12-10"))
    assert c.partial_to is None
    assert c.previous.expense == 400.0 and c.current.expense == 800.0


def test_no_comparison_before_the_data_starts(tmp_path):
    tx = _tx(tmp_path, BODY)
    f = Filters.from_store(_store("2024-10-01", "2024-12-31", "2024-12-10"))
    assert ov.compare(f, tx, pd.Timestamp("2024-12-10")).previous is None


def test_one_offs_are_a_separate_part_of_expenses(tmp_path):
    tx = _tx(tmp_path, BODY)  # Renovation is a one-off in the example reference files
    f = Filters.from_store(_store("2024-10-01", "2024-12-31", "2024-12-10"))
    table = ov.monthly_table(f.rows(tx), "uah")
    assert table["one_off"].tolist() == [0.0, 0.0, 1000.0]
    assert table["expense"].tolist() == [400.0, 800.0, 1200.0]
    f2 = Filters.from_store(_store("2024-10-01", "2024-12-31", "2024-12-10", exclude_one_offs=True))
    assert ov.monthly_table(f2.rows(tx), "uah")["expense"].tolist() == [400.0, 800.0, 200.0]


def test_title_counts_only_full_months(tmp_path):
    tx = _tx(tmp_path, BODY)
    f = Filters.from_store(_store("2024-10-01", "2024-12-31", "2024-12-10"))
    table = ov.monthly_table(f.rows(tx), "uah")
    assert (
        ov.monthly_title(table, pd.Timestamp("2024-12-01"))
        == "Доходи перевищували витрати в усіх 2 повних місяцях"
    )
    assert ov.monthly_title(table, None) == "Витрати перевищили доходи в 1 з 3 повних місяців"


@pytest.mark.parametrize(
    "now,before,expected", [(110, 100, 0.1), (50, 0, None), (-10, 100, None), (10, -5, None)]
)
def test_change_is_not_shown_across_zero(now, before, expected):
    assert ov.change(now, before) == (pytest.approx(expected) if expected is not None else None)


def test_render_in_usd_marks_the_partial_month(tmp_path):
    tx = _tx(tmp_path, BODY)
    caption, cards, title, fig, table, *_ = ov.render(
        _store("2024-10-01", "2024-12-31", "2024-12-10", "usd"), tx
    )
    assert "10.12.2024" in caption
    assert len(cards) == 4
    names = [t.name for t in fig.data]
    assert names == ["Доходи", "Витрати", "з них разові", "Нетто"]
    assert fig.data[0].y[0] == pytest.approx(1000.0 / 40)
    assert list(fig.data[0].marker.pattern.shape) == ["", "", "/"]


def test_render_with_no_rows(tmp_path):
    tx = _tx(tmp_path, BODY)
    _, cards, title, fig, _, s_title, s_fig, top_title, top, note = ov.render(
        _store("2024-06-01", "2024-06-30", "2024-12-10"), tx
    )
    assert len(cards) == 4 and len(fig.data) == 0 and len(s_fig.data) == 0
    assert title == "Доходи і витрати по місяцях"
    assert s_title == "Норма заощаджень по місяцях"
    assert top_title == "Найбільші категорії витрат"
    assert note == ""


def test_layout_ids_use_the_page_prefix():
    ids = []

    def walk(node):
        if getattr(node, "id", None):
            ids.append(node.id)
        children = getattr(node, "children", None)
        for child in children if isinstance(children, list) else [children]:
            if hasattr(child, "to_plotly_json"):
                walk(child)

    walk(ov.layout())
    assert ids and all(i.startswith("overview-") for i in ids)


def test_three_month_savings_rate_weights_by_income():
    table = pd.DataFrame(
        {
            "month": pd.date_range("2024-01-01", periods=3, freq="MS"),
            "income": [1000.0, 100.0, 1000.0],
            "net": [500.0, -400.0, 500.0],
        }
    )
    table["savings_rate"] = table["net"] / table["income"]
    st = ov.savings_table(table)
    assert st["avg3"].isna().tolist() == [True, True, False]
    assert st["avg3"].iloc[2] == pytest.approx(600 / 2100)


def test_savings_axis_shows_extreme_months_in_full():
    table = pd.DataFrame(
        {
            "month": pd.date_range("2024-01-01", periods=3, freq="MS"),
            "income": [1000.0, 1000.0, 900.0],
            "net": [500.0, 500.0, -4500.0],
        }
    )
    table["savings_rate"] = table["net"] / table["income"]
    st = ov.savings_table(table)
    assert not st["low_income"].any()
    fig = ov.savings_figure(st, None)
    assert fig.layout.yaxis.range is None  # autorange: -500% is drawn where it is
    assert not fig.layout.annotations


def test_savings_chart_fills_width_for_short_period():
    table = pd.DataFrame(
        {
            "month": pd.date_range("2024-01-01", periods=3, freq="MS"),
            "income": [1000.0] * 3,
            "net": [100.0, 200.0, 300.0],
        }
    )
    table["savings_rate"] = table["net"] / table["income"]
    fig = ov.savings_figure(ov.savings_table(table), None)
    assert tuple(fig.layout.xaxis.range) == (-0.5, 2.5)  # no empty margins at the sides
    assert fig.layout.height is None  # the height follows the card


def _low_income_table():
    # January: the salary came in February, so January income is 5% of the median month
    table = pd.DataFrame(
        {
            "month": pd.date_range("2024-01-01", periods=4, freq="MS"),
            "income": [50.0, 2000.0, 1000.0, 1000.0],
            "net": [-950.0, 1000.0, 300.0, 200.0],
        }
    )
    table["savings_rate"] = table["net"] / table["income"]
    return table


def test_low_income_month_has_no_monthly_rate():
    st = ov.savings_table(_low_income_table())
    assert st["low_income"].tolist() == [True, False, False, False]
    assert pd.isna(st["rate"].iloc[0]) and st["rate"].iloc[1] == pytest.approx(0.5)
    # the 3-month average still counts the January money
    assert st["avg3"].iloc[2] == pytest.approx(350 / 3050)


def test_low_income_month_left_out_of_title_and_marked():
    st = ov.savings_table(_low_income_table())
    title = ov.savings_title(st, None)
    assert "найвища 50% (лют 2024)" in title and "найнижча 20% (кві 2024)" in title.replace(
        "квіт", "кві"
    )
    fig = ov.savings_figure(st, None)
    names = [t.name for t in fig.data]
    assert names == ["Середнє за 3 місяці", "За місяць", "Дохід замалий для розрахунку"]
    assert list(fig.data[2].x) == ["січ 2024"] and list(fig.data[2].y) == [0.0]
    assert "січ 2024" in ov.low_income_note(st)


def test_threshold_ignores_months_without_income():
    table = pd.DataFrame(
        {
            "month": pd.date_range("2024-01-01", periods=3, freq="MS"),
            "income": [0.0, 1000.0, 300.0],
            "net": [-100.0, 500.0, 100.0],
        }
    )
    table["savings_rate"] = table["net"] / table["income"].where(table["income"] > 0)
    st = ov.savings_table(table)
    # median of months with income is 650; 300 is 46% of it - a normal month
    assert not st["low_income"].any()
    assert ov.low_income_note(st) == ""


def test_top_categories_with_change(tmp_path):
    tx = _tx(tmp_path, BODY)
    f = Filters.from_store(_store("2024-12-01", "2024-12-31", "2024-12-10"))
    c = ov.compare(f, tx, pd.Timestamp("2024-12-10"))
    top = ov.top_categories(f.rows(tx), c.previous_rows, "uah")
    assert top["category"].tolist() == ["Renovation", "Food"]
    assert top["previous"].tolist() == [0.0, 300.0]
    assert top["change"].tolist() == [1000.0, -100.0]
    assert ov.top_title(top, c.current.expense) == "Топ-2 категорій - це 100% усіх витрат"


def test_top_categories_without_previous_period(tmp_path):
    tx = _tx(tmp_path, BODY)
    f = Filters.from_store(_store("2024-10-01", "2024-12-31", "2024-12-10"))
    top = ov.top_categories(f.rows(tx), None, "uah", n=1)
    assert top["category"].tolist() == ["Food"] and top["change"].isna().all()


def _store_cats(start, end, last, categories):
    return {**_store(start, end, last), "categories": categories}


def test_expense_only_categories_switch_to_expense_view(tmp_path):
    tx = _tx(tmp_path, BODY)
    assert ov.expense_only(
        Filters.from_store(_store_cats("2024-11-01", "2024-12-31", "2024-12-10", ["Food"])), tx
    )
    assert not ov.expense_only(
        Filters.from_store(
            _store_cats("2024-11-01", "2024-12-31", "2024-12-10", ["Food", "Salary"])
        ),
        tx,
    )
    assert not ov.expense_only(
        Filters.from_store(_store("2024-11-01", "2024-12-31", "2024-12-10")), tx
    )


def test_shares_use_all_income_and_expenses(tmp_path):
    tx = _tx(tmp_path, BODY)
    f = Filters.from_store(_store_cats("2024-11-01", "2024-11-30", "2024-12-10", ["Food"]))
    sh = ov.shares(f, tx, f.start, f.end)
    assert (sh.expense, sh.all_expense, sh.income) == (800.0, 800.0, 1000.0)
    assert sh.of_expenses == 1.0 and sh.of_income == pytest.approx(0.8)
    assert ov.Shares(10.0, 0.0, 0.0).of_income is None


def test_render_expense_view_has_no_income_or_net(tmp_path):
    tx = _tx(tmp_path, BODY)
    out = ov.render(_store_cats("2024-11-01", "2024-12-31", "2024-12-10", ["Food"]), tx)
    caption, cards, title, fig, _, s_title, s_fig, top_title, _, note = out
    assert note == ""
    assert "лише витрати" in caption
    assert [c.id for c in cards] == [
        "overview-kpi-expense",
        "overview-kpi-share",
        "overview-kpi-income-share",
        "overview-kpi-avg",
    ]
    assert [t.name for t in fig.data] == ["Витрати"]
    # Food share of all expenses: November 100%, December 200 of 1200
    assert list(s_fig.data[0].y) == pytest.approx([1.0, 200 / 1200])
    assert top_title == "Вибрані категорії"
