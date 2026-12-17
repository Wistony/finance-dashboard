"""Tags as their own layer: hidden labels, display names, shop labels and the tag filter (synthetic data)."""

from __future__ import annotations

import shutil

import pandas as pd
import pytest
from conftest import make_settings

from findash.config import EXAMPLES_DIR
from findash.dashboard.filters import Filters, label_options, tags_state
from findash.label_layer import apply_merchant_labels, attach_label_names, drop_hidden
from findash.metrics import filter_tx
from findash.pipeline import build

DICTIONARY = pd.DataFrame(
    {
        "label": ["Coffee", "Old", "Corner shop", "Conf", "Conf city"],
        "type": ["subcategory", "hidden", "merchant", "event", "event"],
        "name": ["Кава", "", "Магазин біля дому", "Конференція", "Конференція"],
    }
)


def test_hidden_labels_are_dropped():
    labels = pd.DataFrame({"id": ["a", "a", "b"], "label": ["Coffee", "Old", "Old"]})
    assert list(drop_hidden(labels, DICTIONARY)["label"]) == ["Coffee"]


def test_label_names_use_dictionary_names_and_merge_equal_ones():
    tx = pd.DataFrame({"id": ["a", "b", "c"]})
    labels = pd.DataFrame(
        {"id": ["a", "b", "b", "z"], "label": ["Coffee", "Conf", "Conf city", "Coffee"]}
    )
    out = attach_label_names(tx, labels, DICTIONARY)
    assert list(out["label_names"]) == [("Кава",), ("Конференція",), ()]


def test_shop_label_becomes_the_merchant():
    tx = pd.DataFrame(
        {
            "id": ["a", "b", "c"],
            "merchant": ["Card transfer", None, "Bean Bar"],
            "merchant_name": ["Card transfer", None, "Bean Bar"],
        }
    )
    labels = pd.DataFrame({"id": ["a", "b"], "label": ["Corner shop", "Corner shop"]})
    out = apply_merchant_labels(tx, labels, DICTIONARY)
    assert list(out["merchant_name"]) == ["Магазин біля дому", "Магазин біля дому", "Bean Bar"]
    assert list(out["merchant"]) == ["Card transfer", "Магазин біля дому", "Bean Bar"]


BODY = (
    "2024-03-10T10:00:00+00:00,Card,Expense,Restaurant,-90.0,UAH,,Coffee,A\n"
    "2024-03-10T11:00:00+00:00,Card,Expense,Restaurant,-300.0,UAH,,,A\n"
    "2024-03-11T10:00:00+00:00,Card,Expense,Transport,-200.0,UAH,,Taxi,A\n"
    "2024-03-11T12:00:00+00:00,Card,Income,Salary,5000.0,UAH,,Side project,A\n"
)


@pytest.fixture
def tx(tmp_path, basic_rates):
    return build(make_settings(tmp_path, {"card": BODY}, basic_rates)).transactions


def test_filter_keeps_rows_with_any_picked_tag(tx):
    assert sorted(filter_tx(tx, labels=["Кава", "Таксі"])["amount"]) == [-200.0, -90.0]
    assert len(filter_tx(tx)) == 4  # no tag picked: untagged rows count too


def test_tag_filter_goes_with_categories(tx):
    assert list(filter_tx(tx, categories=["Restaurant"], labels=["Таксі"])["amount"]) == []


def test_filters_store_carries_tags(tx):
    f = Filters.from_store(
        {
            "start": "2024-03-01",
            "end": "2024-03-31",
            "categories": [],
            "wallets": [],
            "currency": "uah",
            "exclude_one_offs": False,
            "labels": ["Кава"],
        }
    )
    assert list(f.rows(tx)["amount"]) == [-90.0]
    old = Filters.from_store(
        {
            "start": "2024-03-01",
            "end": "2024-03-31",
            "categories": [],
            "wallets": [],
            "currency": "uah",
            "exclude_one_offs": False,
        }
    )
    assert old.labels == ()


def test_tag_options_and_state(tx):
    assert label_options(tx) == ["Side project", "Кава", "Таксі"]
    assert tags_state([])[0]["selected_count"] == "Усі теги"
    assert tags_state(["Кава"])[0]["selected_count"] == "Теги: {num_selected}"


def test_hidden_type_in_reference_file(tmp_path, basic_rates):
    ref = tmp_path / "ref"
    shutil.copytree(EXAMPLES_DIR, ref)
    with open(ref / "labels.csv", "a", encoding="utf-8") as fh:
        fh.write("Taxi,hidden,,,,,,\n")
    text = (
        (ref / "labels.csv")
        .read_text(encoding="utf-8")
        .replace("Taxi,subcategory,Таксі,,,,,\n", "")
    )
    (ref / "labels.csv").write_text(text, encoding="utf-8")
    data = build(make_settings(tmp_path, {"card": BODY}, basic_rates, reference_dir=ref))
    assert "Taxi" not in set(data.labels["label"])
    assert not data.report.by_code("bad_label_type")
    assert label_options(data.transactions) == ["Side project", "Кава"]


def test_habits_picker_offers_tags_after_categories(tmp_path, basic_rates):
    from findash.dashboard.pages import habits as page

    data = build(make_settings(tmp_path, {"card": BODY}, basic_rates))
    f = Filters.from_store(
        {
            "start": "2024-03-01",
            "end": "2024-03-31",
            "categories": [],
            "wallets": [],
            "currency": "uah",
            "exclude_one_offs": False,
        }
    )
    rows = f.rows(data.transactions)
    options = page.category_options(rows, page.picker_tags(data))
    values = [o["value"] for o in options]
    assert values[:3] == [page.ALL, "Restaurant", "Transport"]
    assert values[4:] == ["tag:Кава", "tag:Таксі"]  # income tag "Side project" is not offered
    assert options[3]["disabled"]
    assert list(page.narrow(rows, "tag:Кава")["amount"]) == [-90.0]
    assert page.narrow(rows, "Restaurant") is rows  # categories are narrowed by the calculations
    assert page._scope("tag:Кава") == "Тег «Кава»" and page._category("tag:Кава") is None


def test_other_tags_average_only_from_first_use(tmp_path, basic_rates):
    from findash.dashboard import cache
    from findash.dashboard.pages.labels import other_tags_table
    from findash.label_metrics import other_tags

    body = (
        "2024-01-10T10:00:00+00:00,Card,Expense,Transport,-100.0,UAH,,Taxi,A\n"
        "2024-02-10T10:00:00+00:00,Card,Expense,Restaurant,-60.0,UAH,,Coffee,A\n"
        "2024-03-10T10:00:00+00:00,Card,Expense,Restaurant,-40.0,UAH,,Coffee,A\n"
        "2024-03-11T10:00:00+00:00,Card,Expense,Transport,-200.0,UAH,,Taxi,A\n"
        "2024-03-12T10:00:00+00:00,Card,Expense,Leisure,-500.0,UAH,,Sea trip,A\n"
    )
    rates = [
        (f"{d:%d.%m.%Y}", c, 40.0)
        for d in pd.date_range("2024-01-01", "2024-03-31")
        for c in ("USD", "EUR")
    ]
    data = build(make_settings(tmp_path, {"card": body}, rates))
    f = Filters.from_store(
        {
            "start": "2024-01-01",
            "end": "2024-03-31",
            "categories": [],
            "wallets": [],
            "currency": "uah",
            "exclude_one_offs": False,
            "first_date": "2024-01-01",
            "last_date": "2024-03-31",
        }
    )
    t = other_tags(
        f.rows(data.transactions),
        data.labels,
        data.label_dictionary,
        "uah",
        cache.rows(data.transactions),
        f.full_months(),
    ).set_index("name")
    assert list(t.index) == ["Таксі", "Кава"]  # the trip has its own block
    assert t.loc["Таксі", "per_month"] == pytest.approx(100.0)  # 300 over Jan-Mar
    assert t.loc["Кава", "per_month"] == pytest.approx(50.0)  # 100 over Feb-Mar, not over 3 months
    assert t.loc["Кава", "mean"] == pytest.approx(50.0) and t.loc["Кава", "count"] == 2
    assert other_tags_table(t.reset_index(), "uah") is not None


def test_overview_titles_name_tags():
    from findash.dashboard.pages.overview import picked_words

    base = {
        "start": "2024-03-01",
        "end": "2024-03-31",
        "wallets": [],
        "currency": "uah",
        "exclude_one_offs": False,
    }
    assert picked_words(Filters.from_store({**base, "categories": ["A"]}))[0] == "вибрані категорії"
    assert (
        picked_words(Filters.from_store({**base, "categories": [], "labels": ["Кава"]}))[0]
        == "вибрані теги"
    )
    assert (
        picked_words(Filters.from_store({**base, "categories": ["A"], "labels": ["Кава"]}))[1]
        == "вибраних категорій і тегів"
    )
