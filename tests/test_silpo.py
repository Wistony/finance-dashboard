"""Silpo receipts: reading, linking to bank lines and Spendee, page calculations (invented data)."""

import pandas as pd
import pytest

from findash import silpo as S
from findash.quality import QualityReport

RECEIPTS = (
    "receipt_id,datetime,city,store,total_uah,discount_uah,bonuses_earned,bonuses_used_uah,"
    "items_count,items_sum_uah,promos,receipt_url\n"
    "r1,2026-01-10T18:00:10,Місто,Вулиця 1,100.00,20.00,1.0,0,2,100.00,,\n"
    "r2,2026-02-12T10:00:08,Місто,Вулиця 1,190.00,0,0,10.00,1,200.00,,\n"
    "r3,2026-03-05T12:00:00,Місто,Вулиця 2,50.00,0,0,0,1,50.00,,\n"
    "bad,not-a-date,Місто,Вулиця 1,10,0,0,0,1,10,,\n"
)
ITEMS = (
    "receipt_id,datetime,lager_id,name,unit,quantity,price_uah,line_sum_uah\n"
    "r1,2026-01-10T18:00:10,1,Молоко 2%,900мл,2,30.00,60.00\n"
    "r1,2026-01-10T18:00:10,2,Банани,кг,1,40.00,40.00\n"
    "r2,2026-02-12T10:00:08,1,Молоко 2%,900мл,5,40.00,200.00\n"
    "r3,2026-03-05T12:00:00,1,Молоко 2%,900мл,1,50.00,50.00\n"
)
RULES = "category,words,comment\nМолочне,молоко кефір,\nФрукти,банани,\n"


def _folder(tmp_path, receipts=RECEIPTS, items=ITEMS):
    folder = tmp_path / "silpo"
    folder.mkdir(parents=True)
    (folder / "receipts.csv").write_text(receipts, encoding="utf-8")
    if items is not None:
        (folder / "items.csv").write_text(items, encoding="utf-8")
    return folder


def _statements():
    rows = [
        ("2026-01-10 18:00:02", "Сільпо", -100.00),
        ("2026-01-10 18:30:00", "Сільпо", -100.00),  # same amount later: not the receipt's line
        ("2026-02-12 10:00:00", "SILPO", -190.00),
        ("2026-02-20 09:00:00", "Сільпо", -75.00),  # no receipt
        ("2026-02-20 09:10:00", "Видача готівки Сільпо", -500.00),  # cash: not a purchase
        ("2026-02-21 09:10:00", "Кафе", -50.00),
    ]
    st = pd.DataFrame(rows, columns=["bank_time", "merchant", "bank_amount"])
    st["bank_time"] = pd.to_datetime(st["bank_time"]).dt.tz_localize("Europe/Kyiv")
    return st


def _rates():
    days = pd.date_range("2026-01-01", "2026-03-31")
    return pd.DataFrame({"date": days, "currency": "USD", "rate": 40.0})


def _tx():
    return pd.DataFrame({"id": ["t1", "t2"], "bank_line": pd.array([0, 2], dtype="Int64")})


def _build(tmp_path, folder=None, rules=RULES):
    ref = tmp_path / "ref"
    ref.mkdir(exist_ok=True)
    if rules is not None:
        (ref / "silpo_categories.csv").write_text(rules, encoding="utf-8")
    report = QualityReport()
    s = S.build_silpo(
        folder or _folder(tmp_path), ref, _statements(), _tx(), _rates(), "сільпо|silpo", report
    )
    return s, report


def test_missing_folder_gives_empty(tmp_path):
    report = QualityReport()
    assert S.read_receipts(None, report)[0].empty
    assert S.read_receipts(tmp_path / "nothing", report)[0].empty
    s = S.build_silpo(None, tmp_path, _statements(), _tx(), _rates(), "сільпо", report)
    assert s.empty
    assert S.select(s, pd.Timestamp("2026-01-01"), pd.Timestamp("2026-12-31")).empty
    assert S.coverage(s).empty
    assert S.items_by_transaction(s) == {}


def test_missing_columns_or_items_are_errors(tmp_path):
    report = QualityReport()
    receipts, _ = S.read_receipts(_folder(tmp_path, receipts="receipt_id\nx\n"), report)
    assert receipts.empty and report.by_code("silpo_columns")
    report = QualityReport()
    receipts, _ = S.read_receipts(_folder(tmp_path / "b", items=None), report)
    assert receipts.empty and report.by_code("silpo_no_items")


def test_build_links_receipts_to_bank_lines_and_spendee(tmp_path):
    (tmp_path / "x").mkdir()
    s, report = _build(tmp_path / "x")
    assert report.by_code("silpo_bad_rows")  # the row with a broken date
    r = s.receipts.set_index("receipt_id")
    assert list(r.index) == ["r1", "r2", "r3"]
    assert r.loc["r1", "bank_line"] == 0  # the closest of the two equal amounts
    assert r.loc["r2", "bank_line"] == 2  # "SILPO" in Latin letters, amount after bonuses
    assert pd.isna(r.loc["r3", "bank_line"])  # no bank line (cash or other card)
    assert r.loc["r1", "tx_id"] == "t1" and r.loc["r2", "tx_id"] == "t2"
    assert r.loc["r1", "paid_usd"] == pytest.approx(2.5)
    assert report.stats["Чеків Сільпо, знайдених у виписці / Spendee"] == "2 / 2 з 3"
    # cash withdrawal and other shops are not chain payments
    assert len(s.payments) == 4
    assert s.payments.set_index("bank_line")["receipt_id"].to_dict()[0] == "r1"
    assert set(s.items["category"]) == {"Молочне", "Фрукти"}


def test_unknown_products_go_to_other(tmp_path):
    s, report = _build(tmp_path, rules=None)
    assert set(s.items["category"]) == {S.OTHER}
    assert report.by_code("silpo_uncategorized")


def test_totals_monthly_and_categories(tmp_path):
    s, _ = _build(tmp_path)
    t = S.totals(s, "uah")
    assert t["paid"] == pytest.approx(340)
    assert t["receipts"] == 3 and t["months"] == 3
    assert t["discount_rate"] == pytest.approx(20 / (340 + 10 + 20))
    m = S.monthly(s, "uah").set_index("month")
    assert m.loc["2026-01-01", "discount_rate"] == pytest.approx(20 / 120)
    assert m.loc["2026-02-01", "bonuses_used"] == pytest.approx(10)
    cats = S.by_category(s.items, "uah")
    assert list(cats["category"]) == ["Молочне", "Фрукти"]
    assert cats["share"].sum() == pytest.approx(1)
    table = S.category_month(s.items, "uah")
    assert table.loc["Молочне"].sum() == pytest.approx(310)


def test_price_index_and_changes(tmp_path):
    s, _ = _build(tmp_path)
    idx = S.price_index(s.items).set_index("month")
    # only milk was bought in 3 months: 30 -> 40 -> 50
    assert idx["index_uah"].tolist() == pytest.approx([100, 400 / 3, 500 / 3])
    assert idx["products"].tolist() == [1, 1, 1]
    ch = S.price_changes(s.items)
    assert ch.loc[0, "name"] == "Молоко 2%"
    assert ch.loc[0, "change"] == pytest.approx(50 / 30 - 1)
    assert S.price_index(s.items, min_months=4).empty
    assert S.price_changes(s.items, min_months=4).empty


def test_products_sizes_stores_coverage(tmp_path):
    s, _ = _build(tmp_path)
    top = S.top_products(s.items, "uah")
    assert top.loc[0, "name"] == "Молоко 2%" and top.loc[0, "times"] == 3
    assert S.frequent_products(s.items).loc[0, "times"] == 3
    sizes = S.check_sizes(s.receipts).set_index("size")
    assert sizes["receipts"].sum() == 3
    assert sizes.loc["до 200 грн", "share"] == pytest.approx(1)
    assert S.stores(s.receipts, "uah").loc[0, "store"] == "Вулиця 1"
    cov = S.coverage(s).set_index("month")
    assert cov.loc["2026-01-01", "payments"] == 2 and cov.loc["2026-01-01", "with_receipt"] == 1
    assert cov.loc["2026-02-01", "amount_with_receipt_uah"] == pytest.approx(190)
    by_tx = S.items_by_transaction(s)
    assert set(by_tx) == {"t1", "t2"} and len(by_tx["t1"]) == 2


def test_select_cuts_by_date(tmp_path):
    s, _ = _build(tmp_path)
    part = S.select(s, pd.Timestamp("2026-02-01"), pd.Timestamp("2026-02-28"))
    assert part.receipts["receipt_id"].tolist() == ["r2"]
    assert set(part.items["receipt_id"]) == {"r2"}
