"""Shared calculations, so every page of the dashboard counts the same way.

All amounts are returned as positive numbers: income is money in, expenses
are money out. ``currency`` is "uah" or "usd".
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .label_layer import matches


def income_expense(tx: pd.DataFrame, exclude_one_offs: bool = False) -> pd.DataFrame:
    """Rows that count as income or expenses: transfers are never included."""
    out = tx[tx["kind"].isin(["income", "expense"])]
    if exclude_one_offs:
        out = out[~out["is_one_off"]]
    return out


def filter_tx(
    tx: pd.DataFrame,
    start=None,
    end=None,
    categories=None,
    wallets=None,
    exclude_one_offs: bool = False,
    labels=None,
) -> pd.DataFrame:
    """Income and expense rows within [start, end] (Kyiv dates), optional category / wallet / label lists.

    ``labels`` are label names (``label_names``): a row stays when it has at least one of them.
    """
    out = income_expense(tx, exclude_one_offs)
    if start is not None:
        out = out[out["date"] >= pd.Timestamp(start)]
    if end is not None:
        out = out[out["date"] <= pd.Timestamp(end)]
    if categories:
        out = out[out["category"].isin(categories)]
    if wallets:
        out = out[out["wallet"].isin(wallets)]
    if labels:
        out = out[matches(out["label_names"], labels)] if "label_names" in out else out.iloc[0:0]
    return out


def _amount(rows: pd.DataFrame, kind: str, currency: str) -> float:
    return float(abs(rows.loc[rows["kind"] == kind, f"amount_{currency}"].sum()))


@dataclass
class Totals:
    income: float
    expense: float

    @property
    def net(self) -> float:
        return self.income - self.expense

    @property
    def savings_rate(self) -> float | None:
        return self.net / self.income if self.income else None


def totals(rows: pd.DataFrame, currency: str) -> Totals:
    return Totals(_amount(rows, "income", currency), _amount(rows, "expense", currency))


def previous_period(start, end) -> tuple[pd.Timestamp, pd.Timestamp]:
    """The period of the same length right before [start, end].

    Whole calendar months map to the same number of months before them
    (e.g. Jan-Mar -> Oct-Dec), other ranges to the same number of days.
    """
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if start.day == 1 and (end + pd.Timedelta(days=1)).day == 1:
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        prev_start = start - pd.DateOffset(months=months)
        return prev_start, start - pd.Timedelta(days=1)
    length = end - start
    prev_end = start - pd.Timedelta(days=1)
    return prev_end - length, prev_end


def comparable_period(start, end, last_date=None) -> tuple[pd.Timestamp, pd.Timestamp]:
    """``previous_period``, cut to the same number of days while [start, end] is not over yet.

    Data ends on 14.12 and the period ends on 31.12 -> 1-14 December is compared
    with 1-14 November, not with the whole of November.
    """
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    prev_start, prev_end = previous_period(start, end)
    if last_date is not None:
        last_date = pd.Timestamp(last_date).normalize()
        if last_date < end:
            prev_end = min(prev_end, prev_start + (last_date - start))
    return prev_start, prev_end


def data_covers(start, first_date) -> bool:
    """True when the data reaches back to the month of ``start`` (so a comparison is honest)."""
    return not pd.isna(first_date) and pd.Timestamp(start) >= pd.Timestamp(
        first_date
    ).normalize().replace(day=1)


def full_months(start, end, first_date=None, last_date=None) -> list[pd.Timestamp]:
    """Calendar months wholly inside [start, end] and the data: no cut first month, no unfinished last one.

    Every "average per month" on the dashboard divides by these months only.
    """
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if first_date is not None and not pd.isna(first_date):
        start = max(start, pd.Timestamp(first_date).normalize())
    if last_date is not None and not pd.isna(last_date):
        end = min(end, pd.Timestamp(last_date).normalize())
    return [
        m
        for m in pd.date_range(start.replace(day=1), end, freq="MS")
        if m >= start and m + pd.offsets.MonthEnd(0) <= end
    ]


def monthly(rows: pd.DataFrame, currency: str) -> pd.DataFrame:
    """One row per month: income, expense, net, savings_rate. Months with no data are filled with 0."""
    col = f"amount_{currency}"
    if rows.empty:
        return pd.DataFrame(columns=["month", "income", "expense", "net", "savings_rate"])
    piv = rows.pivot_table(index="month", columns="kind", values=col, aggfunc="sum").abs()
    months = pd.date_range(rows["month"].min(), rows["month"].max(), freq="MS")
    piv = piv.reindex(months).fillna(0.0)
    out = pd.DataFrame(
        {
            "month": months,
            "income": piv.get("income", pd.Series(0.0, index=months)).values,
            "expense": piv.get("expense", pd.Series(0.0, index=months)).values,
        }
    )
    out["net"] = out["income"] - out["expense"]
    out["savings_rate"] = out["net"] / out["income"].where(out["income"] > 0)
    return out


def by_category(rows: pd.DataFrame, currency: str, kind: str = "expense") -> pd.DataFrame:
    """Total and share per category, largest first."""
    sel = rows[rows["kind"] == kind]
    out = (
        sel.groupby("category")[f"amount_{currency}"]
        .agg(["sum", "count"])
        .abs()
        .rename(columns={"sum": "amount", "count": "transactions"})
        .sort_values("amount", ascending=False)
        .reset_index()
    )
    total = out["amount"].sum()
    out["share"] = out["amount"] / total if total else 0.0
    return out


def category_change(current: pd.DataFrame, previous: pd.DataFrame, currency: str) -> pd.DataFrame:
    """Expense per category now vs the previous period, sorted by the size of the change."""
    a = by_category(current, currency).set_index("category")["amount"]
    b = by_category(previous, currency).set_index("category")["amount"]
    out = pd.DataFrame({"current": a, "previous": b}).fillna(0.0)
    out["change"] = out["current"] - out["previous"]
    return out.reindex(out["change"].abs().sort_values(ascending=False).index).reset_index(
        names="category"
    )


def category_month(rows: pd.DataFrame, currency: str) -> pd.DataFrame:
    """Expense matrix: categories x months (for the heat map)."""
    sel = rows[rows["kind"] == "expense"]
    if sel.empty:
        return pd.DataFrame()
    piv = sel.pivot_table(
        index="category", columns="month", values=f"amount_{currency}", aggfunc="sum"
    ).abs()
    months = pd.date_range(sel["month"].min(), sel["month"].max(), freq="MS")
    piv = piv.reindex(columns=months).fillna(0.0)
    return piv.loc[piv.sum(axis=1).sort_values(ascending=False).index]


def yearly_summary(tx: pd.DataFrame, exclude_one_offs: bool = False) -> pd.DataFrame:
    """Income, expenses, net and savings rate per calendar year (Kyiv dates), in UAH and USD."""
    rows = income_expense(tx, exclude_one_offs).assign(year=lambda d: d["date"].dt.year)
    out = pd.DataFrame(index=sorted(rows["year"].unique()))
    out.index.name = "year"
    for cur in ("uah", "usd"):
        col = f"amount_{cur}"
        out[f"income_{cur}"] = rows[rows["kind"] == "income"].groupby("year")[col].sum()
        out[f"expense_{cur}"] = -rows[rows["kind"] == "expense"].groupby("year")[col].sum()
    out = out.fillna(0.0)
    out["net_uah"] = out["income_uah"] - out["expense_uah"]
    out["savings_rate"] = out["net_uah"] / out["income_uah"].where(out["income_uah"] != 0)
    return out.round(2)
