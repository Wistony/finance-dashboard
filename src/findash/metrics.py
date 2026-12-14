"""Shared calculations, so every page of the dashboard counts the same way."""

from __future__ import annotations

import pandas as pd


def income_expense(tx: pd.DataFrame, exclude_one_offs: bool = False) -> pd.DataFrame:
    """Rows that count as income or expenses: transfers are never included."""
    out = tx[tx["kind"].isin(["income", "expense"])]
    if exclude_one_offs:
        out = out[~out["is_one_off"]]
    return out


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
