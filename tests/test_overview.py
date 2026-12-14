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
    return {"start": start, "end": end, "categories": [], "wallets": [], "currency": currency,
            "exclude_one_offs": exclude_one_offs, "last_date": last}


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
    assert ov.monthly_title(table, pd.Timestamp("2024-12-01")) == \
        "Доходи перевищували витрати в усіх 2 повних місяцях"
    assert ov.monthly_title(table, None) == "Витрати перевищили доходи в 1 з 3 повних місяців"


@pytest.mark.parametrize("now,before,expected", [(110, 100, 0.1), (50, 0, None), (-10, 100, None), (10, -5, None)])
def test_change_is_not_shown_across_zero(now, before, expected):
    assert ov.change(now, before) == (pytest.approx(expected) if expected is not None else None)


def test_render_in_usd_marks_the_partial_month(tmp_path):
    tx = _tx(tmp_path, BODY)
    caption, cards, title, fig, table = ov.render(_store("2024-10-01", "2024-12-31", "2024-12-10", "usd"), tx)
    assert "10.12.2024" in caption
    assert len(cards) == 4
    names = [t.name for t in fig.data]
    assert names == ["Доходи", "Витрати", "з них разові", "Нетто"]
    assert fig.data[0].y[0] == pytest.approx(1000.0 / 40)
    assert list(fig.data[0].marker.pattern.shape) == ["", "", "/"]


def test_render_with_no_rows(tmp_path):
    tx = _tx(tmp_path, BODY)
    _, cards, title, fig, _ = ov.render(_store("2024-06-01", "2024-06-30", "2024-12-10"), tx)
    assert len(cards) == 4 and len(fig.data) == 0
    assert title == "Доходи і витрати по місяцях"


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
