"""Label calculations on small synthetic tables (no personal data)."""

import pandas as pd

from findash.label_metrics import (
    classify_gaps,
    coverage,
    coverage_by,
    group_categories,
    groups,
    labeled_expenses,
    subscription_gaps,
    subscription_matrix,
    subscriptions_by_year,
)


def _rows():
    data = [
        # id, date, kind, category, amount_uah
        ("a", "2024-01-05", "expense", "Food", -100.0),
        ("b", "2024-01-06", "expense", "Travel", -300.0),
        ("c", "2024-01-07", "expense", "Food", -200.0),
        ("d", "2024-02-05", "expense", "Fun", -50.0),
        ("e", "2024-04-05", "expense", "Fun", -50.0),
        ("f", "2024-02-10", "expense", "Fun", -80.0),
        ("g", "2024-01-10", "income", "Salary", 1000.0),
    ]
    df = pd.DataFrame(data, columns=["id", "date", "kind", "category", "amount_uah"])
    df["date"] = pd.to_datetime(df["date"])
    df["month"] = df["date"].dt.to_period("M").dt.to_timestamp()
    df["amount_usd"] = df["amount_uah"] / 40
    return df


LABELS = pd.DataFrame(
    {
        "id": ["b", "c", "c", "d", "e", "f", "g"],
        "label": ["Sea", "Sea", "Sea city", "Music", "Music", "Coffee", "Job"],
    }
)
DICT = pd.DataFrame(
    {
        "label": ["Sea", "Sea city", "Music", "Coffee", "Job"],
        "type": ["trip", "trip", "subscription", "subcategory", "income_source"],
        "name": ["Sea 2024", "Sea 2024", "Music service", "Coffee", "Job"],
        "start_date": pd.to_datetime(["2024-01-06", "2024-01-06", None, None, None]),
        "end_date": pd.to_datetime(["2024-01-08", "2024-01-08", None, None, None]),
        "days": pd.array([3, 3, None, None, None], dtype="Int64"),
    }
)


def test_labeled_expenses_skips_income_and_keeps_dictionary_type():
    lab = labeled_expenses(_rows(), LABELS, DICT)
    assert "g" not in set(lab["id"])
    assert set(lab.loc[lab["label"] == "Music", "label_type"]) == {"subscription"}


def test_coverage_counts_and_amounts():
    cov = coverage(_rows(), LABELS, "uah")
    assert (cov.expenses, cov.labeled) == (6, 5)
    assert cov.amount == 780.0 and cov.labeled_amount == 680.0
    assert round(cov.amount_share, 4) == round(680 / 780, 4)


def test_coverage_empty_has_no_share():
    cov = coverage(_rows().iloc[0:0], LABELS, "uah")
    assert cov.count_share is None and cov.amount_share is None


def test_coverage_by_month_fills_empty_months():
    out = coverage_by(_rows(), LABELS, "uah", "month")
    assert list(out["month"].dt.month) == [1, 2, 3, 4]
    march = out[out["month"].dt.month == 3].iloc[0]
    assert march["amount"] == 0 and pd.isna(march["share"])
    jan = out[out["month"].dt.month == 1].iloc[0]
    assert round(jan["share"], 4) == round(500 / 600, 4)


def test_coverage_by_category_largest_first():
    out = coverage_by(_rows(), LABELS, "uah", "category")
    assert out["category"].tolist()[-1] == "Fun" and out["amount"].is_monotonic_decreasing
    assert out.set_index("category").loc["Food", "share"] == 200 / 300


def test_trip_with_two_labels_counted_once():
    trips = groups(_rows(), LABELS, DICT, "uah", "trip")
    assert trips["name"].tolist() == ["Sea 2024"]
    row = trips.iloc[0]
    assert row["amount"] == 500.0 and row["transactions"] == 2  # "c" has both labels
    assert row["days"] == 3 and round(row["per_day"], 2) == round(500 / 3, 2)


def test_no_days_no_cost_per_day():
    trips = groups(
        _rows(), LABELS, DICT.assign(days=pd.array([None] * 5, dtype="Int64")), "uah", "trip"
    )
    assert pd.isna(trips.iloc[0]["days"]) and pd.isna(trips.iloc[0]["per_day"])


def test_trip_amounts_in_usd():
    assert groups(_rows(), LABELS, DICT, "usd", "trip").iloc[0]["amount"] == 12.5


def test_no_trips_gives_empty_table():
    assert groups(_rows(), LABELS, DICT, "uah", "event").empty


def test_trip_categories():
    comp = group_categories(_rows(), LABELS, DICT, "uah", "trip")
    assert comp[["category", "amount"]].values.tolist() == [["Travel", 300.0], ["Food", 200.0]]


def test_subscription_matrix_and_gap():
    matrix = subscription_matrix(_rows(), LABELS, DICT, "uah")
    assert list(matrix.index) == ["Music service"]
    assert list(matrix.columns.month) == [2, 3, 4]
    gaps = subscription_gaps(matrix)
    assert gaps["month"].dt.month.tolist() == [3]
    assert subscription_gaps(matrix, complete_until=pd.Timestamp("2024-03-01")).empty
    assert subscription_gaps(matrix, max_run=0).empty  # a longer break is not a gap


def test_gap_needs_paid_months_on_both_sides():
    months = list(pd.date_range("2024-01-01", "2024-06-01", freq="MS"))
    matrix = pd.DataFrame([[0, 5, 0, 0, 5, 0]], index=["S"], columns=months, dtype=float)
    assert subscription_gaps(matrix)["month"].dt.month.tolist() == [3, 4]


def test_subscription_matrix_uses_given_months():
    months = list(pd.date_range("2024-01-01", "2024-04-01", freq="MS"))
    matrix = subscription_matrix(_rows(), LABELS, DICT, "uah", months)
    assert list(matrix.columns) == months and matrix.iloc[0, 0] == 0


def test_subscriptions_by_year():
    out = subscriptions_by_year(_rows(), LABELS, DICT, "uah")
    assert out.loc["Music service", 2024] == 100.0


def test_gap_without_similar_payment_is_a_pause_and_with_one_is_unlabeled():
    months = list(pd.date_range("2024-02-01", "2024-04-01", freq="MS"))
    rows = _rows()
    gaps = pd.DataFrame({"name": ["Music service"], "month": [months[1]]})
    out = classify_gaps(gaps, rows, LABELS, DICT)
    assert out["status"].tolist() == ["pause"]  # nothing in Fun around 50 in March

    extra = pd.DataFrame(
        {
            "id": ["x", "y"],
            "date": pd.to_datetime(["2024-03-05", "2024-03-06"]),
            "kind": "expense",
            "category": ["Fun", "Food"],
            "amount_uah": [-51.0, -50.0],
        }
    )
    extra["month"] = extra["date"].dt.to_period("M").dt.to_timestamp()
    extra["amount_usd"] = extra["amount_uah"] / 40
    out = classify_gaps(gaps, pd.concat([rows, extra], ignore_index=True), LABELS, DICT)
    assert out["status"].tolist() == ["unlabeled"]  # only the same category counts
    assert out["amount_uah"].tolist() == [51.0] and out["date"].dt.day.tolist() == [5]


def test_classify_no_gaps():
    assert classify_gaps(pd.DataFrame(), _rows(), LABELS, DICT).empty


def test_usual_amount_comes_from_neighbour_months():
    """An old cheap price must not hide a payment near today's price."""
    data = [
        ("p1", "2023-01-05", -100.0),
        ("p2", "2024-02-05", -200.0),
        ("p3", "2024-04-05", -200.0),
        ("u", "2024-03-05", -205.0),
    ]
    rows = pd.DataFrame(data, columns=["id", "date", "amount_uah"]).assign(
        kind="expense", category="Fun"
    )
    rows["date"] = pd.to_datetime(rows["date"])
    rows["month"] = rows["date"].dt.to_period("M").dt.to_timestamp()
    labels = pd.DataFrame({"id": ["p1", "p2", "p3"], "label": "Music"})
    gaps = pd.DataFrame({"name": ["Music service"], "month": [pd.Timestamp("2024-03-01")]})
    assert classify_gaps(gaps, rows, labels, DICT)["status"].tolist() == ["unlabeled"]
