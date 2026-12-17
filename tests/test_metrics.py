import pandas as pd
import pytest

from findash import metrics as m


def _tx(rows):
    """rows: (date, kind, category, amount_uah, wallet, is_one_off)."""
    df = pd.DataFrame(
        rows, columns=["date", "kind", "category", "amount_uah", "wallet", "is_one_off"]
    )
    df["date"] = pd.to_datetime(df["date"])
    df["month"] = df["date"].dt.to_period("M").dt.to_timestamp()
    df["amount_usd"] = df["amount_uah"] / 40
    return df


TX = _tx(
    [
        ("2024-01-05", "income", "Salary", 1000.0, "Card", False),
        ("2024-01-10", "expense", "Food", -300.0, "Card", False),
        ("2024-01-12", "transfer", None, -500.0, "Card", False),
        ("2024-03-01", "income", "Salary", 1000.0, "Card", False),
        ("2024-03-02", "expense", "Food", -200.0, "Cash", False),
        ("2024-03-03", "expense", "Laptop", -600.0, "Card", True),
    ]
)


def test_transfers_and_one_offs_excluded():
    assert len(m.filter_tx(TX)) == 5
    assert len(m.filter_tx(TX, exclude_one_offs=True)) == 4


def test_filters():
    rows = m.filter_tx(TX, start="2024-03-01", end="2024-03-31", wallets=["Card"])
    assert set(rows["category"]) == {"Salary", "Laptop"}


def test_totals_and_savings_rate():
    t = m.totals(m.filter_tx(TX), "uah")
    assert (t.income, t.expense, t.net) == (2000.0, 1100.0, 900.0)
    assert t.savings_rate == pytest.approx(0.45)
    assert m.totals(m.filter_tx(TX), "usd").income == pytest.approx(50.0)


def test_savings_rate_without_income():
    assert m.Totals(0.0, 10.0).savings_rate is None


def test_previous_period_whole_months():
    assert m.previous_period("2024-01-01", "2024-03-31") == (
        pd.Timestamp("2023-10-01"),
        pd.Timestamp("2023-12-31"),
    )


def test_previous_period_days():
    assert m.previous_period("2024-01-11", "2024-01-20") == (
        pd.Timestamp("2024-01-01"),
        pd.Timestamp("2024-01-10"),
    )


def test_monthly_fills_empty_months():
    out = m.monthly(m.filter_tx(TX), "uah")
    assert list(out["month"].dt.month) == [1, 2, 3]
    assert out.loc[1, "income"] == 0.0
    assert out.loc[2, "expense"] == 800.0


def test_by_category_shares():
    out = m.by_category(m.filter_tx(TX), "uah")
    assert list(out["category"]) == ["Laptop", "Food"]
    assert out["share"].sum() == pytest.approx(1.0)


def test_category_change():
    cur = m.filter_tx(TX, start="2024-03-01")
    prev = m.filter_tx(TX, end="2024-02-29")
    out = m.category_change(cur, prev, "uah").set_index("category")
    assert out.loc["Food", "change"] == -100.0
    assert out.loc["Laptop", "change"] == 600.0


def test_category_month_matrix():
    out = m.category_month(m.filter_tx(TX), "uah")
    assert out.loc["Food"].tolist() == [300.0, 0.0, 200.0]


def test_comparable_period_cuts_previous_period_while_current_is_not_over():
    from findash.metrics import comparable_period

    full = comparable_period("2024-12-01", "2024-12-31")
    assert full == (pd.Timestamp("2024-11-01"), pd.Timestamp("2024-11-30"))
    cut = comparable_period("2024-12-01", "2024-12-31", pd.Timestamp("2024-12-14"))
    assert cut == (pd.Timestamp("2024-11-01"), pd.Timestamp("2024-11-14"))
    assert comparable_period("2024-12-01", "2024-12-31", pd.Timestamp("2025-01-05")) == full


def test_data_covers_needs_the_whole_month_of_start():
    from findash.metrics import data_covers

    assert data_covers("2024-03-01", pd.Timestamp("2024-03-20"))
    assert not data_covers("2024-02-28", pd.Timestamp("2024-03-20"))
    assert not data_covers("2024-03-01", pd.NaT)
