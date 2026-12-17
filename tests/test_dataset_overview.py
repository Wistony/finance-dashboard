"""«Про дані»: summary of the whole dataset (synthetic data only)."""

import pandas as pd
from conftest import make_settings
from test_dashboard import _find

from findash.dashboard.app import create_app
from findash.dataset_overview import summarize
from findash.pipeline import build

CARD = (
    "2024-03-09T12:00:00+00:00,Card,Expense,Food,-30.0,UAH,,,A\n"
    "2024-03-10T12:00:00+00:00,Card,Expense,Taxi,-10.0,UAH,,,A\n"
    "2024-03-11T12:00:00+00:00,Card,Income,Salary,100.0,UAH,,,A\n"
    "2024-03-11T13:00:00+00:00,Card,Outgoing Transfer,Transfer,-20.0,UAH,,,A\n"
)
CASH = (
    "2024-03-11T13:00:00+00:00,Cash,Incoming Transfer,Transfer,20.0,UAH,,,A\n"
    "2024-03-12T21:30:00+00:00,Cash,Expense,Food,-5.0,UAH,,,A\n"
)


def _data(tmp_path, basic_rates):
    return build(make_settings(tmp_path, {"card": CARD, "cash": CASH}, basic_rates))


def test_counts_cover_the_whole_dataset(tmp_path, basic_rates):
    o = summarize(_data(tmp_path, basic_rates).transactions)
    assert o.transactions == 6 and o.income == 1 and o.expenses == 3 and o.transfers == 2
    assert o.expense_categories == 2 and o.income_categories == 1
    assert [(w.wallet, w.count, w.currency) for w in o.wallets] == [
        ("Card", 4, "UAH"),
        ("Cash", 2, "UAH"),
    ]
    assert o.first == pd.Timestamp("2024-03-09")
    assert o.last == pd.Timestamp("2024-03-12")  # 21:30 UTC is 23:30 in Kyiv: same day
    assert o.months == 1 and o.mono_rows == 0


def test_shares_by_count_and_by_amount(tmp_path, basic_rates):
    tx = _data(tmp_path, basic_rates).transactions.copy()
    is_taxi = tx["category"] == "Taxi"
    tx["label_names"] = [("Taxi",) if t else () for t in is_taxi]
    o = summarize(tx)
    assert o.tags == 1
    assert (o.with_tag.count, o.with_tag.total) == (1, 3)
    assert round(o.with_tag.count_pct) == 33 and round(o.with_tag.amount_pct) == 22  # 10 of 45


def test_mono_statements_and_issues_are_counted(tmp_path, basic_rates):
    data = _data(tmp_path, basic_rates)
    statements = pd.DataFrame(
        {
            "bank_time": pd.to_datetime(["2024-03-01 10:00", "2024-03-20 23:30"]).tz_localize(
                "Europe/Kyiv"
            )
        }
    )

    class Issue:
        def __init__(self, severity):
            self.severity = severity

    o = summarize(
        data.transactions, statements, [Issue("error"), Issue("warning"), Issue("warning")]
    )
    assert o.mono_rows == 2
    assert (o.mono_first, o.mono_last) == (pd.Timestamp("2024-03-01"), pd.Timestamp("2024-03-20"))
    assert o.issues == {"error": 1, "warning": 2}


def test_window_opens_from_the_filter_bar(tmp_path, basic_rates):
    app = create_app(_data(tmp_path, basic_rates))
    assert _find(app.layout, "data-open") is not None
    window = _find(app.layout, "data-window")
    assert "d-none" in window.className and _find(window, "data-close") is not None
    text = str(window)
    assert "Фільтри на нього не впливають" in text and "Перекази між своїми гаманцями" in text
