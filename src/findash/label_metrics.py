"""Calculations for the "Мітки" page: trips, events, subscriptions and how many expenses have labels.

Inputs are the rows the page already filtered (``Filters.rows``) plus the label tables from
``Dataset``: ``labels`` (id, label, source) and ``label_dictionary`` (label, type, name,
start_date, end_date). Only expenses are counted. Amounts are positive, ``currency`` is
"uah" or "usd".

Labels with the same ``name`` in the dictionary are one trip or event. A transaction that has
two such labels is counted once for that name.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

GROUP_COLUMNS = [
    "name",
    "amount",
    "transactions",
    "first_payment",
    "last_payment",
    "start_date",
    "end_date",
    "days",
    "per_day",
]


def _expenses(rows: pd.DataFrame) -> pd.DataFrame:
    return rows[rows["kind"] == "expense"]


def labeled_expenses(
    rows: pd.DataFrame, labels: pd.DataFrame, dictionary: pd.DataFrame
) -> pd.DataFrame:
    """One row per (expense, label) with ``label_type`` and ``name`` from the dictionary.

    Labels missing from the dictionary keep them empty.
    """
    exp = _expenses(rows)
    cols = ["label", "type", "name", "start_date", "end_date", "days"]
    dic = (
        dictionary.reindex(columns=cols)
        .drop_duplicates("label")
        .rename(columns={"type": "label_type"})
    )
    return (
        labels[["id", "label"]].merge(exp, on="id", how="inner").merge(dic, on="label", how="left")
    )


# ---------- coverage ----------


@dataclass
class Coverage:
    expenses: int  # number of expense transactions
    labeled: int  # of them with at least one label
    amount: float
    labeled_amount: float

    @property
    def count_share(self) -> float | None:
        return self.labeled / self.expenses if self.expenses else None

    @property
    def amount_share(self) -> float | None:
        return self.labeled_amount / self.amount if self.amount else None


def _is_labeled(exp: pd.DataFrame, labels: pd.DataFrame) -> pd.Series:
    return exp["id"].isin(set(labels["id"]))


def coverage(rows: pd.DataFrame, labels: pd.DataFrame, currency: str) -> Coverage:
    exp = _expenses(rows)
    col = f"amount_{currency}"
    has = _is_labeled(exp, labels)
    return Coverage(
        len(exp), int(has.sum()), float(exp[col].abs().sum()), float(exp.loc[has, col].abs().sum())
    )


def coverage_by(rows: pd.DataFrame, labels: pd.DataFrame, currency: str, by: str) -> pd.DataFrame:
    """Share of expenses with a label per ``by`` ("month" or "category"): amount, labeled, share."""
    exp = _expenses(rows)
    if exp.empty:
        return pd.DataFrame(
            columns=[by, "amount", "labeled", "share", "transactions", "labeled_transactions"]
        )
    col = f"amount_{currency}"
    work = pd.DataFrame({by: exp[by], "amount": exp[col].abs(), "has": _is_labeled(exp, labels)})
    work["labeled"] = work["amount"].where(work["has"], 0.0)
    out = (
        work.groupby(by)
        .agg(
            amount=("amount", "sum"),
            labeled=("labeled", "sum"),
            transactions=("has", "size"),
            labeled_transactions=("has", "sum"),
        )
        .reset_index()
    )
    out["share"] = out["labeled"] / out["amount"].where(out["amount"] > 0)
    if by == "month":
        months = pd.date_range(out["month"].min(), out["month"].max(), freq="MS")
        out = out.set_index("month").reindex(months).rename_axis("month").reset_index()
        out[["amount", "labeled", "transactions", "labeled_transactions"]] = out[
            ["amount", "labeled", "transactions", "labeled_transactions"]
        ].fillna(0)
        return out
    return out.sort_values("amount", ascending=False).reset_index(drop=True)


# ---------- trips and events ----------


def groups(
    rows: pd.DataFrame,
    labels: pd.DataFrame,
    dictionary: pd.DataFrame,
    currency: str,
    label_type: str,
) -> pd.DataFrame:
    """Trips (``label_type="trip"``) or events: one row per name, most recent first.

    ``days`` is the dictionary's ``days`` column (how long the trip really lasted, filled in by Max);
    without it there is no ``per_day``: dates in the dictionary may be the span of prepayments.
    ``first_payment`` / ``last_payment`` are the dates of the payments themselves.
    """
    lab = labeled_expenses(rows, labels, dictionary)
    lab = lab[(lab["label_type"] == label_type)].drop_duplicates(["id", "name"])
    if lab.empty:
        return pd.DataFrame(columns=GROUP_COLUMNS)
    col = f"amount_{currency}"
    out = (
        lab.assign(value=lab[col].abs())
        .groupby("name")
        .agg(
            amount=("value", "sum"),
            transactions=("id", "size"),
            first_payment=("date", "min"),
            last_payment=("date", "max"),
            start_date=("start_date", "min"),
            end_date=("end_date", "max"),
            days=("days", "max"),
        )
        .reset_index()
    )
    out["days"] = pd.to_numeric(out["days"], errors="coerce").astype("Int64")
    out["per_day"] = out["amount"] / out["days"].astype(float)
    order = out["start_date"].fillna(out["first_payment"])
    return (
        out.assign(_o=order)
        .sort_values("_o", ascending=False)
        .drop(columns="_o")
        .reset_index(drop=True)[GROUP_COLUMNS]
    )


def group_categories(
    rows: pd.DataFrame,
    labels: pd.DataFrame,
    dictionary: pd.DataFrame,
    currency: str,
    label_type: str,
) -> pd.DataFrame:
    """What each trip or event consists of: amount per (name, category), long format."""
    lab = labeled_expenses(rows, labels, dictionary)
    lab = lab[(lab["label_type"] == label_type)].drop_duplicates(["id", "name"])
    if lab.empty:
        return pd.DataFrame(columns=["name", "category", "amount"])
    col = f"amount_{currency}"
    return (
        lab.assign(amount=lab[col].abs())
        .groupby(["name", "category"])["amount"]
        .sum()
        .reset_index()
        .sort_values(["name", "amount"], ascending=[True, False])
        .reset_index(drop=True)
    )


# ---------- subscriptions ----------


def subscription_matrix(
    rows: pd.DataFrame,
    labels: pd.DataFrame,
    dictionary: pd.DataFrame,
    currency: str,
    months: list[pd.Timestamp] | None = None,
) -> pd.DataFrame:
    """Services (dictionary name) x months, paid amount; 0 where nothing was paid.

    ``months`` - the columns to show (the whole selected period); by default from the first to the
    last month with a payment. Services are ordered by total, largest first.
    """
    lab = labeled_expenses(rows, labels, dictionary)
    lab = lab[lab["label_type"] == "subscription"].drop_duplicates(["id", "name"])
    if lab.empty:
        return pd.DataFrame()
    col = f"amount_{currency}"
    piv = lab.assign(value=lab[col].abs()).pivot_table(
        index="name", columns="month", values="value", aggfunc="sum"
    )
    if months is None:
        months = list(pd.date_range(lab["month"].min(), lab["month"].max(), freq="MS"))
    piv = piv.reindex(columns=months).fillna(0.0)
    piv = piv.loc[piv.sum(axis=1) > 0]
    return piv.loc[piv.sum(axis=1).sort_values(ascending=False).index]


def subscription_gaps(
    matrix: pd.DataFrame, complete_until: pd.Timestamp | None = None, max_run: int = 3
) -> pd.DataFrame:
    """Short breaks in a paid subscription: up to ``max_run`` months in a row without a payment,
    with paid months right before and right after.

    Only facts: a gap may be a paused subscription, a payment for several months or a payment
    without a label. Longer breaks look like a stopped subscription and are not listed.
    Months from ``complete_until`` on (the unfinished last month) are not checked.
    """
    out = []
    for name, row in matrix.iterrows():
        values = list(row.items())
        i = 0
        while i < len(values):
            if values[i][1] > 0:
                i += 1
                continue
            j = i
            while j < len(values) and values[j][1] == 0:
                j += 1
            inside = i > 0 and j < len(values)
            if inside and j - i <= max_run:
                out += [
                    (name, m)
                    for m, _ in values[i:j]
                    if complete_until is None or m < complete_until
                ]
            i = j
    return pd.DataFrame(out, columns=["name", "month"])


def classify_gaps(
    gaps: pd.DataFrame,
    rows: pd.DataFrame,
    labels: pd.DataFrame,
    dictionary: pd.DataFrame,
    tolerance: float = 0.05,
) -> pd.DataFrame:
    """Tell a pause from a payment that has no label.

    For each gap month looks for an expense without any label in the same month, in the category the
    service is usually paid from, within ``tolerance`` of its usual amount in UAH - the median single
    payment in the nearest paid months before and after the gap (prices drift, so not all-time).
    Found -> ``status`` "unlabeled" with the candidate's ``date`` and ``amount_uah``; none -> "pause".
    """
    cols = ["name", "month", "status", "date", "amount_uah"]
    if gaps.empty:
        return pd.DataFrame(columns=cols)
    lab = labeled_expenses(rows, labels, dictionary)
    lab = lab[lab["label_type"] == "subscription"].drop_duplicates(["id", "name"])
    exp = rows[rows["kind"] == "expense"]
    unlabeled = exp[~exp["id"].isin(set(labels["id"]))]
    out = []
    for g in gaps.itertuples():
        paid = lab[lab["name"] == g.name]
        before, after = paid[paid["month"] < g.month], paid[paid["month"] > g.month]
        near = pd.concat(
            [
                before[before["month"] == before["month"].max()],
                after[after["month"] == after["month"].min()],
            ]
        )
        cand = unlabeled.iloc[0:0]
        if not near.empty:
            usual = near["amount_uah"].abs().median()
            category = paid["category"].mode().iloc[0]
            cand = unlabeled[
                (unlabeled["month"] == g.month)
                & (unlabeled["category"] == category)
                & ((unlabeled["amount_uah"].abs() - usual).abs() <= tolerance * usual)
            ]
        if cand.empty:
            out.append((g.name, g.month, "pause", pd.NaT, None))
        else:
            best = cand.iloc[((cand["amount_uah"].abs() - usual).abs()).argmin()]
            out.append((g.name, g.month, "unlabeled", best["date"], abs(float(best["amount_uah"]))))
    return pd.DataFrame(out, columns=cols)


def subscriptions_by_year(
    rows: pd.DataFrame, labels: pd.DataFrame, dictionary: pd.DataFrame, currency: str
) -> pd.DataFrame:
    """Paid per service per calendar year: services x years, largest services first."""
    lab = labeled_expenses(rows, labels, dictionary)
    lab = lab[lab["label_type"] == "subscription"].drop_duplicates(["id", "name"])
    if lab.empty:
        return pd.DataFrame()
    col = f"amount_{currency}"
    piv = (
        lab.assign(value=lab[col].abs(), year=lab["date"].dt.year)
        .pivot_table(index="name", columns="year", values="value", aggfunc="sum")
        .fillna(0.0)
    )
    return piv.loc[piv.sum(axis=1).sort_values(ascending=False).index]


# ---------- other tags (not trips, events or subscriptions) ----------

OTHER_EXCLUDED = ("trip", "event", "subscription", "income_source", "cashback", "hidden")
OTHER_COLUMNS = ["name", "amount", "count", "mean", "per_month", "months", "first_month"]


def other_tags(
    rows: pd.DataFrame,
    labels: pd.DataFrame,
    dictionary: pd.DataFrame,
    currency: str,
    history: pd.DataFrame,
    full_months: list[pd.Timestamp],
) -> pd.DataFrame:
    """Expense tags that are not trips, events or subscriptions (e.g. coffee, taxi), largest total first.

    ``history`` - the same selection over all time: it tells when a tag was first used.
    ``per_month`` - the total of the whole months (``full_months``) from that first month on, divided by
    their number; empty when there is no such month. A tag used for only a part of the period is not
    averaged over months when it was not used yet.
    """
    lab = labeled_expenses(rows, labels, dictionary)
    lab = lab[~lab["label_type"].isin(OTHER_EXCLUDED)].assign(
        name=lambda d: d["name"].fillna(d["label"])
    )
    if lab.empty:
        return pd.DataFrame(columns=OTHER_COLUMNS)
    lab = lab.drop_duplicates(["id", "name"]).assign(_a=lambda d: d[f"amount_{currency}"].abs())
    hist = labeled_expenses(history, labels, dictionary)
    hist = hist.assign(name=hist["name"].fillna(hist["label"]))
    first = hist.groupby("name")["month"].min()
    full = pd.DatetimeIndex(full_months)
    out = []
    for name, g in lab.groupby("name"):
        start = first.get(name, g["month"].min())
        months = full[full >= start]
        in_full = g.loc[g["month"].isin(months), "_a"].sum()
        out.append(
            {
                "name": name,
                "amount": float(g["_a"].sum()),
                "count": len(g),
                "mean": float(g["_a"].mean()),
                "per_month": float(in_full / len(months)) if len(months) else None,
                "months": len(months),
                "first_month": start,
            }
        )
    return pd.DataFrame(out, columns=OTHER_COLUMNS).sort_values(
        "amount", ascending=False, ignore_index=True
    )
