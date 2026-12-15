import shutil

import pandas as pd
import pytest

from findash.config import EXAMPLES_DIR
from findash.metrics import yearly_summary
from findash.pipeline import build
from conftest import make_settings

CARD = (
    "2024-03-10T12:00:00+00:00,Card,Income,Salary,1000.0,UAH,,,A\n"
    "2024-03-10T13:00:00+00:00,Card,Expense,\"Food & Drink\",-200.0,UAH,,\"Coffee ,Friend\",A\n"
    "2024-03-10T22:30:00+00:00,Card,Expense,Restaurant,-50.0,UAH,,,A\n"          # 00:30 Kyiv on the 11th
    "2024-03-11T10:00:00+00:00,Card,Outgoing Transfer,,-300.0,UAH,,,A\n"
    "2024-03-11T11:00:00+00:00,Card,Outgoing Transfer,,-400.0,UAH,,,A\n"
    "2024-03-12T09:00:00+00:00,Card,Expense,Renovation,-100.0,UAH,,,A\n"
)
CASH = (
    "2024-03-11T10:00:30+00:00,Cash,Incoming Transfer,,300.0,UAH,,,A\n"
    "2024-03-11T12:00:00+00:00,Cash,Income,\"Bonus \",20.0,UAH,,,A\n"
)
USD = (
    "2024-03-11T11:02:00+00:00,Savings,Incoming Transfer,,9.8,USD,,,A\n"  # 400 UAH -> 9.8 USD
)


@pytest.fixture
def data(tmp_path, basic_rates):
    settings = make_settings(tmp_path, {"card": CARD, "cash": CASH, "savings": USD}, basic_rates)
    return build(settings)


def test_kyiv_date(data):
    tx = data.transactions.set_index("category")
    assert tx.loc["Restaurant", "date"] == pd.Timestamp("2024-03-11")


def test_trimmed_category(data):
    assert "Bonus" in set(data.transactions["category"])
    assert data.report.by_code("trimmed_spaces")


def test_labels_split_and_trimmed(data):
    assert sorted(data.labels["label"]) == ["Coffee", "Friend"]


def test_transfers_paired_including_exchange(data):
    tx = data.transactions
    assert tx.loc[tx["is_transfer"], "transfer_pair"].notna().all()
    assert not data.report.by_code("unpaired_transfer")
    ex = data.exchanges.iloc[0]
    assert ex["sent_currency"] == "UAH" and ex["received_currency"] == "USD"
    assert ex["result_uah"] == pytest.approx(9.8 * 40 - 400)  # 8 UAH lost on the exchange


def test_transfers_are_not_income_or_expense(data):
    summary = yearly_summary(data.transactions).loc[2024]
    assert summary["income_uah"] == pytest.approx(1020.0)
    assert summary["expense_uah"] == pytest.approx(350.0)
    assert summary["savings_rate"] == pytest.approx((1020 - 350) / 1020, abs=0.01)


def test_category_one_off(data):
    one_off = data.transactions[data.transactions["is_one_off"]]
    assert list(one_off["category"]) == ["Renovation"]
    summary = yearly_summary(data.transactions, exclude_one_offs=True).loc[2024]
    assert summary["expense_uah"] == pytest.approx(250.0)


def test_unpaired_transfer_is_reported(tmp_path, basic_rates):
    lonely = "2024-03-10T12:00:00+00:00,Card,Outgoing Transfer,,-300.0,UAH,,,A\n"
    data = build(make_settings(tmp_path, {"card": lonely}, basic_rates))
    assert data.report.by_code("unpaired_transfer")


def test_one_off_rule_by_transaction(tmp_path, basic_rates):
    ref = tmp_path / "ref"
    shutil.copytree(EXAMPLES_DIR, ref)
    (ref / "one_offs.yaml").write_text(
        "one_offs:\n"
        "  - name: Test\n"
        "    match: {date: 2024-03-10, wallet: Card, category: Food & Drink, amount: -200}\n"
        "  - name: Nothing\n"
        "    match: {category: Missing}\n",
        encoding="utf-8")
    data = build(make_settings(tmp_path, {"card": CARD}, basic_rates, reference_dir=ref))
    one_off = data.transactions[data.transactions["is_one_off"]]
    assert list(one_off["one_off_name"]) == ["Test"]
    assert data.report.by_code("one_off_no_match")


def test_unknown_label_is_reported(tmp_path, basic_rates):
    body = "2024-03-10T12:00:00+00:00,Card,Expense,Other,-5.0,UAH,,BrandNewLabel,A\n"
    data = build(make_settings(tmp_path, {"card": body}, basic_rates))
    assert "BrandNewLabel" in data.report.by_code("unknown_label")[0].details


def test_row_with_unreadable_date_is_reported_and_left_out(tmp_path, basic_rates):
    broken = CARD + "not-a-date,Card,Expense,Restaurant,-70.0,UAH,,,A\n"
    data = build(make_settings(tmp_path, {"card": broken, "cash": CASH, "savings": USD}, basic_rates))
    assert data.report.by_code("bad_date")
    assert len(data.transactions) == 9 and data.transactions["date"].notna().all()
