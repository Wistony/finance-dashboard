"""Silpo receipts: read them, link them to bank lines and Spendee, and count what the page shows.

Receipts come from the Silpo loyalty account (``receipts.csv`` and ``items.csv`` in ``silpo_dir``):

- ``receipts.csv``: receipt_id, datetime (Kyiv local time, no zone), city, store, total_uah (paid),
  discount_uah, bonuses_earned (points), bonuses_used_uah, items_sum_uah, promos.
- ``items.csv``: receipt_id, lager_id (product code), name, unit, quantity, price_uah (per unit, after
  discounts), line_sum_uah. A negative quantity is a return.

Linking. A receipt is the Mono statement line at the chain (merchant matches ``silpo_merchant``) with
exactly the same amount and the closest bank time no more than ``MATCH_WINDOW`` away. Each line is
used once. The Spendee transaction is the one the statement line was matched to (``mono.attach_merchants``).

Product categories come from the optional reference file ``silpo_categories.csv``
(category, words, comment): a product belongs to the first row that lists the first word of its name
(case does not matter). Products that no row lists go to ``OTHER``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .autolabel import read_csv_optional
from .quality import ERROR, INFO, WARNING, QualityReport
from .rates import lookup_rates

MATCH_WINDOW = pd.Timedelta(minutes=10)
OTHER = "Інше"
CATEGORY_COLUMNS = ["category", "words", "comment"]
MIN_MONTHS = 3  # a product is in the price index when it was bought in at least this many months
SIZES = [(0, 200, "до 200 грн"), (200, 1000, "200-1000 грн"), (1000, np.inf, "від 1000 грн")]

RECEIPT_COLUMNS = {
    "receipt_id": str,
    "datetime": str,
    "city": str,
    "store": str,
    "total_uah": float,
    "discount_uah": float,
    "bonuses_earned": float,
    "bonuses_used_uah": float,
    "items_sum_uah": float,
    "promos": str,
}
ITEM_COLUMNS = {
    "receipt_id": str,
    "lager_id": str,
    "name": str,
    "unit": str,
    "quantity": float,
    "price_uah": float,
    "line_sum_uah": float,
}


@dataclass
class Silpo:
    """Receipts, their products and the chain's card payments; all tables are empty without receipts."""

    # receipt_id, time, date, month, city, store, paid/discount/bonuses_used/items_sum _uah and _usd,
    # bonuses_earned, promos, items, bank_line, tx_id
    receipts: pd.DataFrame = field(default_factory=pd.DataFrame)
    # receipt_id, time, date, month, lager_id, name, unit, quantity, price_uah/_usd, line_uah/_usd, category
    items: pd.DataFrame = field(default_factory=pd.DataFrame)
    # Mono statement payments at the chain: bank_line, time, date, month, amount_uah, receipt_id
    payments: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def empty(self) -> bool:
        return self.receipts.empty


# ---------- reading ----------


def _read(path: Path, columns: dict, report: QualityReport) -> pd.DataFrame | None:
    table = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    missing = [c for c in columns if c not in table.columns]
    if missing:
        report.add(
            ERROR,
            "silpo_columns",
            f"У файлі чеків Сільпо {path.name} бракує колонок: {', '.join(missing)}",
            hint="Чеки не показано. Напиши Claude, щоб він вивантажив чеки ще раз.",
        )
        return None
    table = table[list(columns)].copy()
    for name, kind in columns.items():
        if kind is float:
            table[name] = pd.to_numeric(table[name], errors="coerce")
    return table


def read_receipts(folder: Path | None, report: QualityReport) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Receipts and items with a parsed time; missing folder or files -> two empty tables."""
    empty = pd.DataFrame(), pd.DataFrame()
    if folder is None or not (Path(folder) / "receipts.csv").exists():
        return empty
    receipts = _read(Path(folder) / "receipts.csv", RECEIPT_COLUMNS, report)
    items_path = Path(folder) / "items.csv"
    items = _read(items_path, ITEM_COLUMNS, report) if items_path.exists() else None
    if receipts is None or items is None:
        if items is None and receipts is not None:
            report.add(ERROR, "silpo_no_items", f"Немає файла {items_path.name} поруч із чеками")
        return empty
    receipts["time"] = pd.to_datetime(receipts["datetime"], errors="coerce")
    bad = receipts["time"].isna() | receipts["total_uah"].isna()
    if bad.any():
        report.add(
            WARNING,
            "silpo_bad_rows",
            f"Не вдалося прочитати {int(bad.sum())} чеків Сільпо",
            hint="Ці чеки пропущено.",
        )
    receipts = receipts[~bad].drop(columns="datetime").drop_duplicates("receipt_id")
    items = items[items["receipt_id"].isin(receipts["receipt_id"])].dropna(
        subset=["price_uah", "line_sum_uah", "quantity"]
    )
    items = items.merge(receipts[["receipt_id", "time"]], on="receipt_id")
    return receipts.reset_index(drop=True), items.reset_index(drop=True)


def categorize(items: pd.DataFrame, rules: pd.DataFrame) -> pd.Series:
    """Product category by the first word of the name (first matching rule wins)."""
    lookup: dict[str, str] = {}
    for row in rules.itertuples(index=False):
        for word in str(row.words).lower().split():
            lookup.setdefault(word, row.category)
    first = items["name"].str.strip().str.split().str[0].str.lower()
    return first.map(lookup).fillna(OTHER)


# ---------- linking ----------


def chain_payments(statements: pd.DataFrame, pattern: str) -> pd.DataFrame:
    """Card payments at the chain from the Mono statements (cash withdrawals at the till excluded)."""
    cols = ["bank_line", "time", "amount_uah"]
    if statements.empty:
        return pd.DataFrame(columns=cols)
    merchant = statements["merchant"].fillna("").str.strip()
    ours = merchant.str.fullmatch(pattern, case=False) & (statements["bank_amount"] < 0)
    st = statements[ours]
    return pd.DataFrame(
        {
            "bank_line": st.index,
            "time": st["bank_time"].dt.tz_localize(None),
            "amount_uah": -st["bank_amount"],
        }
    ).reset_index(drop=True)


def match_payments(receipts: pd.DataFrame, payments: pd.DataFrame) -> pd.Series:
    """Statement line for each receipt: same amount, closest time within ``MATCH_WINDOW``."""
    out = pd.Series(pd.NA, index=receipts.index, dtype="Int64")
    if receipts.empty or payments.empty:
        return out
    r = receipts[["time", "total_uah"]].rename_axis("r").reset_index()
    r["key"] = r["total_uah"].round(2)
    p = payments.assign(key=payments["amount_uah"].round(2))
    pairs = r.merge(p, on="key", suffixes=("", "_bank"))
    pairs["gap"] = (pairs["time_bank"] - pairs["time"]).abs()
    pairs = pairs[pairs["gap"] <= MATCH_WINDOW].sort_values(["gap", "r", "bank_line"])
    used_r, used_line = set(), set()
    for row in pairs.itertuples():
        if row.r in used_r or row.bank_line in used_line:
            continue
        used_r.add(row.r)
        used_line.add(row.bank_line)
        out.loc[row.r] = row.bank_line
    return out


# ---------- building ----------


def _add_dates(table: pd.DataFrame) -> pd.DataFrame:
    table["date"] = table["time"].dt.normalize()
    table["month"] = table["time"].dt.to_period("M").dt.to_timestamp()
    return table


def build_silpo(
    folder: Path | None,
    reference_dir: Path,
    statements: pd.DataFrame,
    tx: pd.DataFrame,
    rates: pd.DataFrame,
    pattern: str,
    report: QualityReport,
) -> Silpo:
    receipts, items = read_receipts(folder, report)
    if receipts.empty:
        return Silpo()
    receipts = _add_dates(receipts)
    items = _add_dates(items)
    usd = lookup_rates(receipts["date"], "USD", rates)["rate"]
    receipts = receipts.rename(columns={"total_uah": "paid_uah"})
    for name in ("paid", "discount", "bonuses_used", "items_sum"):
        receipts[f"{name}_usd"] = receipts[f"{name}_uah"] / usd
    receipts["items"] = receipts["receipt_id"].map(items.groupby("receipt_id").size()).fillna(0)
    rate_of = dict(zip(receipts["receipt_id"], usd))
    item_usd = items["receipt_id"].map(rate_of)
    items = items.rename(columns={"line_sum_uah": "line_uah"})
    items["price_usd"] = items["price_uah"] / item_usd
    items["line_usd"] = items["line_uah"] / item_usd

    rules = read_csv_optional(reference_dir / "silpo_categories.csv", CATEGORY_COLUMNS, report)
    items["category"] = categorize(items, rules)

    payments = chain_payments(statements, pattern)
    receipts["bank_line"] = match_payments(
        receipts.rename(columns={"paid_uah": "total_uah"}), payments
    )
    line_tx = {}
    if "bank_line" in tx.columns:
        linked = tx.dropna(subset=["bank_line"])
        line_tx = dict(zip(linked["bank_line"].astype(int), linked["id"]))
    receipts["tx_id"] = receipts["bank_line"].map(
        lambda v: line_tx.get(int(v)) if pd.notna(v) else None
    )
    by_line = receipts.dropna(subset=["bank_line"]).set_index("bank_line")["receipt_id"]
    payments["receipt_id"] = payments["bank_line"].map(by_line)
    payments = _add_dates(payments)

    n, in_bank, in_spendee = (
        len(receipts),
        receipts["bank_line"].notna().sum(),
        receipts["tx_id"].notna().sum(),
    )
    report.stats["Чеків Сільпо"] = n
    report.stats["Чеків Сільпо, знайдених у виписці / Spendee"] = f"{in_bank} / {in_spendee} з {n}"
    unknown = items["category"].eq(OTHER).mean()
    if len(items) and unknown > 0.2:
        report.add(
            INFO,
            "silpo_uncategorized",
            f"{unknown:.0%} товарів Сільпо без категорії (у групі «{OTHER}»)",
            hint="Напиши Claude, щоб він доповнив розкладку товарів за категоріями.",
        )
    return Silpo(receipts, items, payments)


# ---------- page calculations ----------


def select(s: Silpo, start: pd.Timestamp, end: pd.Timestamp) -> Silpo:
    """Receipts, items and payments with dates from start to end (inclusive)."""
    if s.empty:
        return s

    def cut(t: pd.DataFrame) -> pd.DataFrame:
        return t[(t["date"] >= start) & (t["date"] <= end)]

    return Silpo(cut(s.receipts), cut(s.items), cut(s.payments))


def monthly(s: Silpo, currency: str) -> pd.DataFrame:
    """Per month: paid, discount, bonuses used and earned, receipts, discount rate."""
    r = s.receipts
    out = r.groupby("month").agg(
        paid=(f"paid_{currency}", "sum"),
        discount=(f"discount_{currency}", "sum"),
        bonuses_used=(f"bonuses_used_{currency}", "sum"),
        bonuses_earned=("bonuses_earned", "sum"),
        receipts=("receipt_id", "size"),
        with_discount=("discount_uah", lambda v: int((v > 0).sum())),
    )
    full = out["paid"] + out["bonuses_used"] + out["discount"]
    out["discount_rate"] = (out["discount"] / full).where(full > 0, 0.0)
    return out.reset_index()


def totals(s: Silpo, currency: str) -> dict:
    r = s.receipts
    paid = r[f"paid_{currency}"].sum()
    discount = r[f"discount_{currency}"].sum()
    used = r[f"bonuses_used_{currency}"].sum()
    n = len(r)
    return {
        "paid": paid,
        "discount": discount,
        "bonuses_used": used,
        "bonuses_earned": r["bonuses_earned"].sum(),
        "receipts": n,
        "check": paid / n if n else 0.0,
        "items_per_receipt": r["items"].mean() if n else 0.0,
        "discount_rate": discount / (paid + used + discount) if paid + used + discount else 0.0,
        "months": r["month"].nunique(),
    }


def by_category(items: pd.DataFrame, currency: str) -> pd.DataFrame:
    """Spending per product category, largest first, with its share."""
    col = f"line_{currency}"
    out = items.groupby("category")[col].sum().rename("amount").reset_index()
    out = out[out["amount"] > 0].sort_values("amount", ascending=False)
    total = out["amount"].sum()
    out["share"] = out["amount"] / total if total else 0.0
    return out.reset_index(drop=True)


def category_month(items: pd.DataFrame, currency: str) -> pd.DataFrame:
    """Category x month spending table (rows: categories, largest first)."""
    col = f"line_{currency}"
    table = items.pivot_table(
        index="category", columns="month", values=col, aggfunc="sum", fill_value=0
    )
    return table.loc[table.sum(axis=1).sort_values(ascending=False).index]


def repeated(items: pd.DataFrame, min_months: int = MIN_MONTHS) -> pd.DataFrame:
    """Items (returns excluded) of products bought in at least ``min_months`` different months."""
    bought = items[items["quantity"] > 0]
    months = bought.groupby("lager_id")["month"].nunique()
    return bought[bought["lager_id"].isin(months[months >= min_months].index)]


def price_index(items: pd.DataFrame, min_months: int = MIN_MONTHS) -> pd.DataFrame:
    """Personal price index of repeated products, first month = 100, in UAH and USD.

    Each product's monthly median price is divided by its own average over the period, then the
    month is the spend-weighted geometric mean of those ratios. Products come and go between months,
    so comparing each one with itself keeps a new expensive product from looking like inflation.
    """
    rep = repeated(items, min_months)
    cols = ["month", "index_uah", "index_usd", "products"]
    if rep.empty:
        return pd.DataFrame(columns=cols)
    weight = rep.groupby("lager_id")["line_uah"].sum().clip(lower=0.01)
    out = {"month": sorted(rep["month"].unique())}
    for cur in ("uah", "usd"):
        p = (
            rep.groupby(["lager_id", "month"])[f"price_{cur}"]
            .median()
            .rename("price")
            .reset_index()
        )
        p["ratio"] = p["price"] / p.groupby("lager_id")["price"].transform("mean")
        p["w"] = p["lager_id"].map(weight)
        p["lw"] = np.log(p["ratio"]) * p["w"]
        g = p.groupby("month")
        idx = np.exp(g["lw"].sum() / g["w"].sum())
        out[f"index_{cur}"] = (100 * idx / idx.iloc[0]).reindex(out["month"]).to_numpy()
        out["products"] = g.size().reindex(out["month"]).to_numpy()
    return pd.DataFrame(out)[cols]


def price_changes(items: pd.DataFrame, min_months: int = MIN_MONTHS) -> pd.DataFrame:
    """Repeated products: median price in the first and last month bought, change, spend."""
    rep = repeated(items, min_months)
    cols = [
        "name",
        "unit",
        "first_month",
        "first_price",
        "last_month",
        "last_price",
        "change",
        "months",
        "spend",
    ]
    if rep.empty:
        return pd.DataFrame(columns=cols)
    monthly_price = rep.groupby(["lager_id", "month"])["price_uah"].median().reset_index()
    first = monthly_price.groupby("lager_id").first()
    last = monthly_price.groupby("lager_id").last()
    info = rep.groupby("lager_id").agg(
        name=("name", "last"),
        unit=("unit", "last"),
        months=("month", "nunique"),
        spend=("line_uah", "sum"),
    )
    out = info.assign(
        first_month=first["month"],
        first_price=first["price_uah"],
        last_month=last["month"],
        last_price=last["price_uah"],
    )
    out["change"] = out["last_price"] / out["first_price"] - 1
    return out.sort_values("spend", ascending=False).reset_index(drop=True)[cols]


def top_products(items: pd.DataFrame, currency: str, n: int = 10) -> pd.DataFrame:
    """Products by spending: name, amount, times bought (receipts), category."""
    col = f"line_{currency}"
    out = items.groupby("lager_id").agg(
        name=("name", "last"),
        category=("category", "last"),
        amount=(col, "sum"),
        times=("receipt_id", "nunique"),
    )
    return out.sort_values("amount", ascending=False).head(n).reset_index(drop=True)


def frequent_products(items: pd.DataFrame, n: int = 10) -> pd.DataFrame:
    """Products by number of receipts they were in."""
    out = (
        items[items["quantity"] > 0]
        .groupby("lager_id")
        .agg(name=("name", "last"), category=("category", "last"), times=("receipt_id", "nunique"))
    )
    return out.sort_values("times", ascending=False).head(n).reset_index(drop=True)


def check_sizes(receipts: pd.DataFrame) -> pd.DataFrame:
    """Small, medium and big shopping trips (by the UAH amount paid): count and spending share."""
    rows = []
    total = receipts["paid_uah"].sum()
    for lo, hi, name in SIZES:
        part = receipts[(receipts["paid_uah"] >= lo) & (receipts["paid_uah"] < hi)]
        rows.append(
            {
                "size": name,
                "receipts": len(part),
                "amount_uah": part["paid_uah"].sum(),
                "share": part["paid_uah"].sum() / total if total else 0.0,
            }
        )
    return pd.DataFrame(rows)


def stores(receipts: pd.DataFrame, currency: str) -> pd.DataFrame:
    col = f"paid_{currency}"
    out = receipts.groupby(["city", "store"]).agg(
        receipts=("receipt_id", "size"), amount=(col, "sum")
    )
    return out.sort_values("amount", ascending=False).reset_index()


def coverage(s: Silpo) -> pd.DataFrame:
    """Per month: card payments at the chain and how many of them have a receipt.

    Only months from the first to the last receipt: older receipts are not in the loyalty history.
    """
    cols = ["month", "payments", "with_receipt", "amount_uah", "amount_with_receipt_uah"]
    if s.empty or s.payments.empty:
        return pd.DataFrame(columns=cols)
    first, last = s.receipts["time"].min(), s.receipts["time"].max()
    p = s.payments[
        (s.payments["time"] >= first - MATCH_WINDOW) & (s.payments["time"] <= last + MATCH_WINDOW)
    ]
    p = p.assign(has=p["receipt_id"].notna())
    out = p.groupby("month").agg(
        payments=("bank_line", "size"),
        with_receipt=("has", "sum"),
        amount_uah=("amount_uah", "sum"),
        amount_with_receipt_uah=("amount_uah", lambda v: v[p.loc[v.index, "has"]].sum()),
    )
    return out.reset_index()[cols]


def items_by_transaction(s: Silpo) -> dict[str, pd.DataFrame]:
    """Products of each receipt, keyed by the Spendee transaction the receipt is linked to."""
    if s.empty:
        return {}
    linked = s.receipts.dropna(subset=["tx_id"])
    tx_of = dict(zip(linked["receipt_id"], linked["tx_id"]))
    items = s.items[s.items["receipt_id"].isin(tx_of)]
    return {tx_of[rid]: part for rid, part in items.groupby("receipt_id", sort=False)}
