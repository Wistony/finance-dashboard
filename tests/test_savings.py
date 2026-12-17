"""Savings recommendations on small synthetic tables (no personal data)."""

import pandas as pd
import pytest

from findash.savings import baseline_period, savings

FIRST, LAST = pd.Timestamp("2023-01-01"), pd.Timestamp("2024-12-31")


def _tx(rows):
    df = pd.DataFrame(rows, columns=["id", "date", "kind", "category", "amount_uah"])
    df["date"] = pd.to_datetime(df["date"])
    df["month"] = df["date"].dt.to_period("M").dt.to_timestamp()
    df["amount_usd"] = df["amount_uah"] / 40
    df["is_one_off"] = False
    return df


def _monthly(year, category, amount, count=1, start_month=1, prefix=None):
    out = []
    for m in range(start_month, 13):
        for i in range(count):
            out.append(
                (
                    f"{prefix or category}-{year}-{m}-{i}",
                    f"{year}-{m:02d}-{10 + i:02d}",
                    "expense",
                    category,
                    -amount,
                )
            )
    return out


EMPTY_LABELS = pd.DataFrame(columns=["id", "label"])
EMPTY_DICT = pd.DataFrame(columns=["label", "type", "name", "start_date", "end_date"])


def _run(
    rows, labels=EMPTY_LABELS, dictionary=EMPTY_DICT, start="2024-01-01", end="2024-12-31", **kw
):
    return savings(_tx(rows), labels, dictionary, "uah", start, end, FIRST, LAST, **kw)


def test_baseline_is_same_span_a_year_earlier_for_short_periods():
    assert baseline_period("2024-07-01", "2024-12-31") == (
        pd.Timestamp("2023-07-01"),
        pd.Timestamp("2023-12-31"),
    )
    # longer than a year: the period of the same length right before
    assert baseline_period("2023-01-01", "2024-12-31") == (
        pd.Timestamp("2021-01-01"),
        pd.Timestamp("2022-12-31"),
    )


def test_growth_saving_is_return_to_previous_level_and_splits_exactly():
    rows = (
        _monthly(2023, "Food", 1000)
        + _monthly(2024, "Food", 1000)
        + _monthly(2023, "Fun", 100, count=2)
        + _monthly(2024, "Fun", 150, count=3)
    )
    res = _run(rows)
    assert res.comparable
    [rec] = res.recommendations
    assert rec.item == "Fun" and rec.kind == "growth"
    assert (rec.now.total, rec.before.total) == (5400, 2400)
    assert rec.now.amount == pytest.approx(5400 / 12)  # 12 whole months
    assert rec.saving == pytest.approx(rec.now.amount - rec.before.amount)
    assert rec.count_effect + rec.check_effect == pytest.approx(rec.saving)
    assert rec.count_effect > 0 and rec.check_effect > 0
    assert res.total == pytest.approx(rec.saving)


def test_small_growth_is_skipped():
    rows = _monthly(2023, "Food", 1000) + _monthly(2024, "Food", 1050)  # +5%: noise
    res = _run(rows)
    assert res.recommendations == []
    assert res.notes == []


@pytest.mark.parametrize("category", ["Family", "Gifts", "Charity", "Utilities & Rent"])
def test_every_category_follows_the_same_rules(category):
    rows = _monthly(2023, category, 100) + _monthly(2024, category, 900)
    res = _run(rows)
    [rec] = res.recommendations
    assert (rec.kind, rec.item, rec.level) == ("growth", category, "category")
    assert rec.saving == pytest.approx(800, rel=0.01)
    assert res.notes == []


def test_one_offs_never_count():
    rows = _monthly(2023, "Food", 1000) + _monthly(2024, "Food", 1000)
    rows.append(("big", "2024-05-01", "expense", "Food", -50000.0))
    tx = _tx(rows)
    tx.loc[tx["id"] == "big", "is_one_off"] = True
    res = savings(tx, EMPTY_LABELS, EMPTY_DICT, "uah", "2024-01-01", "2024-12-31", FIRST, LAST)
    assert res.recommendations == []


def test_late_start_is_new():
    rows = _monthly(2023, "Car", 100, start_month=12) + _monthly(2024, "Car", 3000)
    res = _run(rows)
    assert res.recommendations == []
    assert {n.item: n.kind for n in res.notes} == {"Car": "new"}


def test_label_growth_inside_a_stable_category():
    rows = (
        _monthly(2023, "Cafe", 1000, prefix="meal")
        + _monthly(2024, "Cafe", 800, prefix="meal")
        + _monthly(2023, "Cafe", 100, prefix="coffee")
        + _monthly(2024, "Cafe", 300, prefix="coffee")
    )
    labels = pd.DataFrame({"id": [r[0] for r in rows if r[0].startswith("coffee")], "label": "Cof"})
    dic = pd.DataFrame(
        {
            "label": ["Cof"],
            "type": ["subcategory"],
            "name": ["Coffee"],
            "start_date": [pd.NaT],
            "end_date": [pd.NaT],
        }
    )
    res = _run(rows, labels, dic)
    [rec] = res.recommendations
    assert (rec.item, rec.level, rec.category) == ("Coffee", "label", "Cafe")
    assert rec.saving == pytest.approx(200, rel=0.01)


def test_bundle_and_included_service_paid_lately_is_an_overlap():
    rows = [
        ("b1", "2024-11-08", "expense", "Services", -700.0),
        ("n1", "2024-12-09", "expense", "Services", -370.0),
        ("old", "2023-03-01", "expense", "Services", -300.0),
    ]
    labels = pd.DataFrame({"id": ["b1", "n1", "old"], "label": ["pack", "Stream", "Stream"]})
    dic = pd.DataFrame(
        {
            "label": ["pack", "Stream"],
            "type": ["subscription"] * 2,
            "name": ["Pack", "Stream"],
            "start_date": [pd.NaT] * 2,
            "end_date": [pd.NaT] * 2,
            "includes": ["Stream", ""],
        }
    )
    res = _run(rows, labels, dic)
    [rec] = res.recommendations
    assert rec.kind == "overlap" and rec.item == "Stream" and rec.saving == 370.0
    assert rec.details["bundle"] == "Pack"
    # the new-subscription note for the same service is not repeated
    assert all(n.item != "Stream" for n in res.notes)


def test_no_overlap_without_includes_column():
    rows = [("b1", "2024-11-08", "expense", "Services", -700.0)]
    labels = pd.DataFrame({"id": ["b1"], "label": ["pack"]})
    dic = pd.DataFrame(
        {
            "label": ["pack"],
            "type": ["subscription"],
            "name": ["Pack"],
            "start_date": [pd.NaT],
            "end_date": [pd.NaT],
        }
    )
    assert _run(rows, labels, dic).recommendations == []


def test_short_period_and_missing_baseline_are_not_compared():
    rows = _monthly(2023, "Fun", 100) + _monthly(2024, "Fun", 900)
    assert _run(rows, start="2024-12-01", end="2024-12-31").reason == "short"
    late = savings(
        _tx(rows),
        EMPTY_LABELS,
        EMPTY_DICT,
        "uah",
        "2024-01-01",
        "2024-12-31",
        pd.Timestamp("2023-11-01"),
        LAST,
    )
    assert late.reason == "no_baseline" and late.recommendations == []


def test_payment_months_from_gaps_between_payments():
    from findash.savings import payment_months

    monthly = pd.to_datetime(["2024-01-11", "2024-02-11", "2024-03-12"])
    assert payment_months(pd.Series(monthly)) == 1
    assert payment_months(pd.Series(pd.to_datetime(["2023-05-01", "2024-05-02"]))) == 12
    assert (
        payment_months(pd.Series(pd.to_datetime(["2022-01-01", "2024-01-01"]))) == 1
    )  # a break, not a plan
    assert payment_months(pd.Series(pd.to_datetime(["2024-05-01"]))) == 1


def test_yearly_service_in_a_bundle_saves_a_twelfth_per_month():
    rows = [
        ("b1", "2024-11-08", "expense", "Services", -700.0),
        ("n0", "2023-12-01", "expense", "Services", -1200.0),
        ("n1", "2024-11-30", "expense", "Services", -1200.0),
    ]
    labels = pd.DataFrame({"id": ["b1", "n0", "n1"], "label": ["pack", "Stream", "Stream"]})
    dic = pd.DataFrame(
        {
            "label": ["pack", "Stream"],
            "type": ["subscription"] * 2,
            "name": ["Pack", "Stream"],
            "start_date": [pd.NaT] * 2,
            "end_date": [pd.NaT] * 2,
            "includes": ["Stream", ""],
        }
    )
    [rec] = _run(rows, labels, dic).recommendations
    assert (
        rec.saving == 100.0
        and rec.details["months"] == 12
        and rec.details["service_price"] == 1200.0
    )
