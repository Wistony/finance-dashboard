import pandas as pd
from conftest import HEADER

from findash.loading import clean_transactions, explode_labels, read_spendee
from findash.quality import QualityReport

ROWS = (
    '2024-03-10T12:00:00+00:00,"Card ",Income,"Salary ",1000.0,UAH,,,A\n'
    '2024-03-10T22:30:00+00:00,Card,Expense,Restaurant,-50.0,UAH,,"Coffee ,Taxi",A\n'
    "2024-03-11T09:00:00+00:00,Card,Expense,Other,5.0,UAH,,,A\n"
)


def _load(tmp_path, body=ROWS):
    folder = tmp_path / "spendee"
    folder.mkdir()
    (folder / "card.csv").write_text(HEADER + body, encoding="utf-8")
    report = QualityReport()
    return clean_transactions(read_spendee(folder, report), "Europe/Kyiv", report), report


def test_spaces_are_trimmed_and_reported(tmp_path):
    tx, report = _load(tmp_path)
    assert set(tx["wallet"]) == {"Card"}
    assert "Salary" in set(tx["category"])
    assert len(report.by_code("trimmed_spaces")) == 2


def test_kyiv_date(tmp_path):
    tx, _ = _load(tmp_path)
    assert tx.loc[tx["category"] == "Restaurant", "date"].iloc[0] == pd.Timestamp("2024-03-11")


def test_wrong_sign_is_reported(tmp_path):
    _, report = _load(tmp_path)
    assert report.by_code("unexpected_sign")


def test_labels_split(tmp_path):
    tx, report = _load(tmp_path)
    labels = explode_labels(tx, report)
    assert sorted(labels["label"]) == ["Coffee", "Taxi"]
    assert report.by_code("label_spaces")


def test_missing_column_is_an_error(tmp_path):
    folder = tmp_path / "spendee"
    folder.mkdir()
    (folder / "bad.csv").write_text(
        "Date,Wallet\n2024-01-01T00:00:00+00:00,Card\n", encoding="utf-8"
    )
    report = QualityReport()
    read_spendee(folder, report)
    assert report.has_errors


def test_expense_without_category_is_named_and_reported(tmp_path):
    body = ROWS + "2024-03-12T09:00:00+00:00,Card,Expense,,-20.0,UAH,,,A\n"
    tx, report = _load(tmp_path, body)
    assert "Без категорії" in set(tx["category"])
    assert report.by_code("no_category")
