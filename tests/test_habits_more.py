"""Habits & prices, part 2: merchants, Mono cashback, exchanges, charity (synthetic data)."""

import dataclasses

import pandas as pd
import pytest

from conftest import make_settings
from findash import habits as h
from findash.dashboard.pages import habits as page
from findash.pipeline import build
from test_mono import write_statement

RATES = [(f"{d:%d.%m.%Y}", c, 40.0 if c == "USD" else 44.0)
         for d in pd.date_range("2024-03-01", "2024-03-31") for c in ("USD", "EUR")]
MONO = ("2024-03-10T08:00:00+00:00,Mono,Expense,Food,-100,UAH,,,A\n"
        "2024-03-11T08:00:00+00:00,Mono,Expense,Food,-50,UAH,,,A\n"
        "2024-03-12T08:00:00+00:00,Mono,Expense,Food,-30,UAH,,,A\n"
        "2024-03-13T08:00:00+00:00,Mono,Expense,Gifts,-200,UAH,,,A\n"
        "2024-03-14T08:00:00+00:00,Mono,Expense,Charity,-40,UAH,,,A\n"
        "2024-03-15T08:00:00+00:00,Mono,Income,Other,80,UAH,,,A\n"         # a cashback withdrawal
        "2024-03-20T08:00:00+00:00,Mono,Income,Salary,1000,UAH,,,A\n"
        "2024-03-21T08:00:00+00:00,Mono,Outgoing Transfer,,-4000,UAH,,,A\n")
SAVINGS = "2024-03-21T08:05:00+00:00,Savings,Incoming Transfer,,99,USD,,,A\n"   # 3960 UAH: lost 40


@pytest.fixture
def data(tmp_path):
    settings = make_settings(tmp_path, {"mono": MONO, "savings": SAVINGS}, RATES)
    write_statement(tmp_path / "st", [
        ("10.03.2024 09:55:00", "Bean Bar 12", 5814, -100.0, 1.0),
        ("11.03.2024 09:55:00", "BEAN-BAR", 5814, -50.0, 0.5),
        ("12.03.2024 09:55:00", "Corner Shop", 5411, -30.0, 0.3),
        ("13.03.2024 09:55:00", "Anna K.", 4829, -200.0),
        ("14.03.2024 09:55:00", "1234****5678", 4829, -40.0),
        ("15.03.2024 09:55:00", "Виведення кешбеку 100.00₴", 4829, 80.0),
        ("16.03.2024 09:55:00", "Виведення кешбеку 20.00₴", 4829, 16.0),   # not in Spendee
        ("17.03.2024 09:55:00", "Big Store", 5411, -400.0, 4.0),          # not in Spendee either
    ])
    return build(dataclasses.replace(settings, mono_statements_dir=tmp_path / "st"))


def rows(data):
    tx = data.transactions
    return tx[tx["kind"].isin(["income", "expense"])]


def test_merchant_key_joins_spellings_and_people():
    assert h.merchant_key("Bean Bar 12") == h.merchant_key("BEAN-BAR") == "beanbar"
    assert h.merchant_key("Anna K.") == h.merchant_key("1234****5678") == "people"
    assert h.merchant_key("Corner Shop") != "people"


def test_top_merchants(data):
    t = h.top_merchants(rows(data), "uah").set_index("merchant")
    assert t.loc["Bean Bar", "count"] == 2 and t.loc["Bean Bar", "amount"] == 150.0   # number dropped
    assert t.loc[h.PEOPLE, "count"] == 2                                              # name + card number
    assert t["share"].sum() == pytest.approx(1.0)
    food = h.top_merchants(rows(data), "uah", category="Food")
    assert set(food["merchant"]) == {"Bean Bar", "Corner Shop"}


def test_merchant_coverage(data):
    assert h.merchant_coverage(rows(data), "uah") == pytest.approx(1.0)


def test_cashback_is_from_statements_and_flags_spendee_withdrawals(data):
    cb = h.cashback(data.mono_statements, data.transactions, "2024-03-01", "2024-03-31", "M", "uah")
    assert cb.accrued == pytest.approx(5.8)                 # includes the purchase missing in Spendee
    assert cb.withdrawn == pytest.approx(96.0) and cb.withdrawals == 2
    assert cb.in_spendee == pytest.approx(80.0) and cb.in_spendee_count == 1
    usd = h.cashback(data.mono_statements, data.transactions, "2024-03-01", "2024-03-31", "M", "usd")
    assert usd.accrued == pytest.approx(5.8 / 40)
    # Cashback never changes income: only the Spendee rows are income.
    assert rows(data).query("kind == 'income'")["amount_uah"].sum() == 1080.0


def test_cashback_without_statements(data):
    cb = h.cashback(None, data.transactions, "2024-03-01", "2024-03-31", "M", "uah")
    assert cb.accrued == 0 and cb.by_period.empty


def test_exchange_summary(data):
    t = h.exchange_summary(data.exchanges, data.transactions, "2024-03-01", "2024-03-31")
    assert t["direction"].tolist() == ["UAH → USD"]
    assert t.loc[0, "volume"] == 4000.0 and t.loc[0, "result"] == pytest.approx(-40.0)
    assert t.loc[0, "rate"] == pytest.approx(-0.01)
    assert h.exchange_summary(data.exchanges, data.transactions, "2024-03-01", "2024-03-31",
                              wallets=("Other",)).empty


def test_charity_share_of_income(data):
    t = h.charity_by_period(rows(data), "uah", "M")
    assert t.loc[0, "amount"] == 40.0 and t.loc[0, "share"] == pytest.approx(40 / 1080)


def test_part_two_views_render(data):
    cb = h.cashback(data.mono_statements, data.transactions, "2024-03-01", "2024-03-31", "M", "uah")
    assert page.cashback_figure(cb, "uah").data[0].type == "bar"
    page.cashback_caption(cb, "uah")
    page.merchants_table(h.top_merchants(rows(data), "uah"), "uah")
    page.exchanges_view(h.exchange_summary(data.exchanges, data.transactions, "2024-03-01", "2024-03-31"), "uah")
    assert page.charity_figure(h.charity_by_period(rows(data), "uah", "M"), "uah").data
    assert page._rate(-0.0142) == "-1,42%"


@pytest.mark.parametrize("count, check, expected", [
    (-10.0, 5.0, ("Покупок менше", "Чек вищий")),
    (10.0, -5.0, ("Покупок більше", "Чек нижчий")),
    (0.0, 0.0, ("Покупок стільки ж", "Чек той самий")),
])
def test_why_labels_follow_sign(count, check, expected):
    assert page._why_labels(count, check) == expected
