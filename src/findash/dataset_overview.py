"""What the dashboard stands on: a short summary of the whole dataset for the «Про дані» window.

The summary ignores the filters on purpose: it describes the data, not the selected slice.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd


@dataclass
class WalletRow:
    wallet: str
    currency: str
    count: int
    first: pd.Timestamp
    last: pd.Timestamp


@dataclass
class Share:
    count: int  # expenses that have the attribute
    total: int  # all expenses
    amount_pct: float  # share of the expense sum in UAH, 0..100

    @property
    def count_pct(self) -> float:
        return 100 * self.count / self.total if self.total else 0.0


@dataclass
class DatasetOverview:
    transactions: int
    first: pd.Timestamp
    last: pd.Timestamp
    months: int
    wallets: list[WalletRow]
    income: int
    expenses: int
    transfers: int  # rows of transfers between own wallets, never counted as income or expense
    loan_transfers: int  # of them, money lent or returned
    expense_categories: int
    income_categories: int
    tags: int  # distinct visible tags in use
    one_offs: int
    with_tag: Share
    with_merchant: Share
    mono_rows: int = 0  # lines in the Mono card statements
    mono_first: pd.Timestamp | None = None
    mono_last: pd.Timestamp | None = None
    mono_matched: int = 0  # Spendee transactions matched to a statement line
    issues: dict[str, int] = field(default_factory=dict)


def _share(expenses: pd.DataFrame, mask: pd.Series) -> Share:
    amounts = expenses["amount_uah"].abs()
    total = amounts.sum()
    pct = 100 * amounts[mask].sum() / total if total else 0.0
    return Share(int(mask.sum()), len(expenses), float(pct))


def summarize(
    tx: pd.DataFrame, statements: pd.DataFrame | None = None, issues: list | None = None
) -> DatasetOverview:
    dates = tx["date"]
    wallets = [
        WalletRow(
            str(name),
            str(rows["currency"].mode().iat[0]) if rows["currency"].notna().any() else "-",
            len(rows),
            rows["date"].min(),
            rows["date"].max(),
        )
        for name, rows in tx.groupby("wallet", sort=False)
    ]
    wallets.sort(key=lambda w: (-w.count, w.wallet))

    kind = tx["kind"]
    expenses = tx[kind == "expense"]
    tagged = (
        expenses["label_names"].apply(lambda v: bool(v))
        if "label_names" in expenses
        else pd.Series(False, index=expenses.index)
    )
    merchant_col = (
        expenses["merchant_name"]
        if "merchant_name" in expenses
        else pd.Series(pd.NA, index=expenses.index)
    )
    tags = set()
    if "label_names" in tx:
        for names in tx["label_names"]:
            if isinstance(names, tuple):
                tags.update(names)

    overview = DatasetOverview(
        transactions=len(tx),
        first=dates.min(),
        last=dates.max(),
        months=int(tx["date"].dt.to_period("M").nunique()),
        wallets=wallets,
        income=int((kind == "income").sum()),
        expenses=len(expenses),
        transfers=int(tx["is_transfer"].sum()),
        loan_transfers=int(tx["is_loan"].sum()) if "is_loan" in tx else 0,
        expense_categories=int(expenses["category"].nunique()),
        income_categories=int(tx.loc[kind == "income", "category"].nunique()),
        tags=len(tags),
        one_offs=int(tx["is_one_off"].sum()) if "is_one_off" in tx else 0,
        with_tag=_share(expenses, tagged),
        with_merchant=_share(expenses, merchant_col.notna()),
    )
    if statements is not None and not statements.empty:
        bank_days = statements["bank_time"].dt.tz_localize(None).dt.normalize()
        overview.mono_rows = len(statements)
        overview.mono_first, overview.mono_last = bank_days.min(), bank_days.max()
        overview.mono_matched = int(tx["bank_time"].notna().sum()) if "bank_time" in tx else 0
    for issue in issues or []:
        overview.issues[issue.severity] = overview.issues.get(issue.severity, 0) + 1
    return overview
