"""Calculations for the "Звички й ціни" page: average check, count x check, prices, weekdays.

Every function takes rows already filtered by the global filters (``Filters.rows``)
and works on expenses only. Amounts are positive. ``currency`` is "uah" or "usd".

"Check" (чек) = one expense transaction. The average check of a category is its
total divided by the number of transactions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

WEEKDAYS_UA = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"]


def expenses(rows: pd.DataFrame, category: str | None = None) -> pd.DataFrame:
    """Expense rows, optionally of one category (None or "" = every category)."""
    out = rows[rows["kind"] == "expense"]
    if category:
        out = out[out["category"] == category]
    return out


def _amounts(rows: pd.DataFrame, currency: str) -> pd.Series:
    return rows[f"amount_{currency}"].abs()


def check_by_category(rows: pd.DataFrame, currency: str) -> pd.DataFrame:
    """Per category: purchases, total, average and median check. Largest average first."""
    sel = expenses(rows)
    if sel.empty:
        return pd.DataFrame(columns=["category", "count", "amount", "mean", "median"])
    out = (sel.assign(_a=_amounts(sel, currency)).groupby("category")["_a"]
           .agg(count="count", amount="sum", mean="mean", median="median").reset_index())
    return out.sort_values(["mean", "category"], ascending=[False, True]).reset_index(drop=True)


@dataclass(frozen=True)
class CheckStats:
    count: int
    amount: float
    mean: float | None
    median: float | None


def check_stats(rows: pd.DataFrame, currency: str, category: str | None = None) -> CheckStats:
    a = _amounts(expenses(rows, category), currency)
    if a.empty:
        return CheckStats(0, 0.0, None, None)
    return CheckStats(int(a.size), float(a.sum()), float(a.mean()), float(a.median()))


def period_freq(start, end) -> str:
    """Bucket size for trends: years for 2+ years, quarters for 6+ months, months otherwise."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    if months >= 24:
        return "Y"
    if months >= 6:
        return "Q"
    return "M"


def bucket_label(period: pd.Period) -> str:
    if period.freqstr.startswith("Y"):
        return str(period.year)
    if period.freqstr.startswith("Q"):
        return f"{period.quarter} кв. {period.year}"
    return f"{period.month:02d}.{period.year}"


def coverage(periods, start, end) -> list[float]:
    """Share of each bucket's days that lie inside [start, end]: 1.0 = whole, 1/31 = one day of a month."""
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    out = []
    for p in periods:
        a, b = p.start_time.normalize(), p.end_time.normalize()
        inside = (min(b, end) - max(a, start)).days + 1
        out.append(max(inside, 0) / ((b - a).days + 1))
    return out


def partial_buckets(periods, start, end) -> list[bool]:
    """True for a bucket that is only partly inside [start, end] (e.g. data from December only)."""
    return [c < 1 for c in coverage(periods, start, end)]


def count_x_check(rows: pd.DataFrame, currency: str, freq: str, category: str | None = None,
                  start=None, end=None) -> pd.DataFrame:
    """Per period: purchases, total and average check (total = count x average).

    With ``start``/``end`` (the dates the data really covers) buckets cut by them get ``partial``.
    """
    sel = expenses(rows, category)
    if sel.empty:
        return pd.DataFrame(columns=["period", "count", "amount", "mean", "partial"])
    out = (sel.assign(_a=_amounts(sel, currency), period=sel["date"].dt.to_period(freq))
           .groupby("period")["_a"].agg(count="count", amount="sum", mean="mean"))
    full = pd.period_range(out.index.min(), out.index.max(), freq=freq)
    out = out.reindex(full)
    out["count"] = out["count"].fillna(0).astype(int)
    out["amount"] = out["amount"].fillna(0.0)
    out = out.rename_axis("period").reset_index()
    out["partial"] = (partial_buckets(out["period"], start, end) if start is not None and end is not None
                      else False)
    return out


@dataclass(frozen=True)
class Decomposition:
    """Change of spending between two periods split into "more purchases" and "pricier purchases".

    total change = count_effect + check_effect (exactly), using the average of
    both periods as the weight (symmetric, so the order does not matter).
    """
    before: CheckStats
    now: CheckStats

    @property
    def change(self) -> float:
        return self.now.amount - self.before.amount

    @property
    def count_effect(self) -> float | None:
        if self.before.mean is None or self.now.mean is None:
            return None
        return (self.now.count - self.before.count) * (self.now.mean + self.before.mean) / 2

    @property
    def check_effect(self) -> float | None:
        if self.before.mean is None or self.now.mean is None:
            return None
        return (self.now.mean - self.before.mean) * (self.now.count + self.before.count) / 2


def decompose(current: pd.DataFrame, previous: pd.DataFrame, currency: str,
              category: str | None = None) -> Decomposition:
    return Decomposition(check_stats(previous, currency, category), check_stats(current, currency, category))


def price_index(rows: pd.DataFrame, freq: str, category: str | None = None, start=None, end=None) -> pd.DataFrame:
    """Median check per period in UAH and USD, and as an index (base period = 100).

    Shows how much of the price growth in hryvnias is left when counted in dollars.
    The median, not the mean: one big purchase must not look like a price jump.
    A period cut by ``start``/``end`` is ``partial``; one covered by less than half is left out,
    since a few weeks (say, only December) say little about a year's prices. The base is the
    first whole period, or the first period when none is whole.
    """
    sel = expenses(rows, category)
    if sel.empty:
        return pd.DataFrame(columns=["period", "count", "median_uah", "median_usd", "index_uah", "index_usd",
                                     "partial", "is_base"])
    out = (sel.assign(_u=sel["amount_uah"].abs(), _d=sel["amount_usd"].abs(),
                      period=sel["date"].dt.to_period(freq))
           .groupby("period").agg(count=("_u", "count"), median_uah=("_u", "median"), median_usd=("_d", "median"))
           .reset_index())
    if start is not None and end is not None:
        cov = pd.Series(coverage(out["period"], start, end), index=out.index)
        out = out[cov >= 0.5].reset_index(drop=True)
        out["partial"] = cov[cov >= 0.5].lt(1).to_numpy()
    else:
        out["partial"] = False
    if out.empty:
        return out.assign(is_base=pd.Series(dtype=bool), index_uah=pd.Series(dtype=float),
                          index_usd=pd.Series(dtype=float))
    whole = out.index[~out["partial"]]
    base_i = whole[0] if len(whole) else out.index[0]
    out["is_base"] = out.index == base_i
    for cur in ("uah", "usd"):
        base = out.loc[base_i, f"median_{cur}"]
        out[f"index_{cur}"] = out[f"median_{cur}"] / base * 100 if base else float("nan")
    return out


def by_weekday(rows: pd.DataFrame, currency: str, category: str | None = None) -> pd.DataFrame:
    """Purchases, total, share of total and average check per weekday (0 = Monday), all 7 days."""
    sel = expenses(rows, category)
    out = (sel.assign(_a=_amounts(sel, currency), weekday=sel["date"].dt.day_of_week)
           .groupby("weekday")["_a"].agg(count="count", amount="sum", mean="mean")
           .reindex(range(7)))
    out["count"] = out["count"].fillna(0).astype(int)
    out["amount"] = out["amount"].fillna(0.0)
    total = out["amount"].sum()
    out["share"] = out["amount"] / total if total else 0.0
    out["day"] = WEEKDAYS_UA
    return out.rename_axis("weekday").reset_index()


# ---------- merchants (Mono statements) ----------

PEOPLE = "Перекази людям"
_PERSON = re.compile(r"[A-ZА-ЯІЇЄҐ][a-zа-яіїєґ'’-]+ [A-ZА-ЯІЇЄҐ]\.")   # "Name S." as the bank shows a person


def merchant_key(name: str) -> str:
    """Spelling-insensitive key: "Equador Coffee", "equadorcoffee" and "EQUADOR-COFFEE 2" are one shop.

    Payments to people (a card number like "5168****1234" or a name like "Name S.") share one key.
    """
    text = str(name).strip()
    if re.search(r"\d{4}\*+\d{4}", text) or re.fullmatch(r"[\d*\s]+", text) or _PERSON.fullmatch(text):
        return "people"
    return re.sub(r"[^a-zа-яіїєґ]", "", text.lower()) or text


def _display_name(variants: pd.Series) -> str:
    """The most common spelling, without phone or shop numbers."""
    name = variants.value_counts().index[0]
    clean = re.sub(r"\s*\+?\d[\d\s-]{2,}\d", "", name)          # phone numbers
    clean = re.sub(r"[\s_#№-]+\d+$", "", clean).strip(" -_,")       # shop number at the end
    return clean or name


def top_merchants(rows: pd.DataFrame, currency: str, n: int = 12, category: str | None = None) -> pd.DataFrame:
    """Largest merchants by total: purchases, total, average check, main category, share of the total."""
    sel = expenses(rows, category)
    sel = sel[sel["merchant"].notna()] if "merchant" in sel else sel.iloc[0:0]
    cols = ["merchant", "count", "amount", "mean", "category", "share"]
    if sel.empty:
        return pd.DataFrame(columns=cols)
    sel = sel.assign(_a=_amounts(sel, currency), _k=sel["merchant"].map(merchant_key))
    grp = sel.groupby("_k")
    out = grp["_a"].agg(count="count", amount="sum", mean="mean")
    out["merchant"] = grp["merchant"].agg(_display_name)
    out.loc[out.index == "people", "merchant"] = PEOPLE
    out["category"] = grp["category"].agg(lambda c: c.value_counts().index[0])
    out["share"] = out["amount"] / out["amount"].sum()
    return out.sort_values("amount", ascending=False).head(n)[cols].reset_index(drop=True)


def merchant_coverage(rows: pd.DataFrame, currency: str, category: str | None = None) -> float | None:
    """Share of the expense total whose merchant is known (only card transactions found in a statement)."""
    sel = expenses(rows, category)
    total = _amounts(sel, currency).sum()
    if not total or "merchant" not in sel:
        return None
    return float(_amounts(sel[sel["merchant"].notna()], currency).sum() / total)


# ---------- Mono cashback ----------

WITHDRAWAL = "Виведення кешбеку"


@dataclass(frozen=True)
class Cashback:
    by_period: pd.DataFrame   # period, amount (accrued cashback)
    accrued: float            # accrued on purchases, before tax
    withdrawn: float          # credited to the card when withdrawn (after tax)
    withdrawals: int
    in_spendee: float         # withdrawals that are also Spendee income (already counted there)
    in_spendee_count: int


def cashback(statements: pd.DataFrame, tx: pd.DataFrame, start, end, freq: str, currency: str) -> Cashback:
    """Mono cashback for [start, end] from the statements; never part of income totals.

    ``tx`` is used only to find cashback withdrawals that were also recorded in Spendee.
    """
    empty = Cashback(pd.DataFrame(columns=["period", "amount"]), 0.0, 0.0, 0, 0.0, 0)
    if statements is None or statements.empty or "cashback" not in statements:
        return empty
    st = statements[(statements["date"] >= pd.Timestamp(start)) & (statements["date"] <= pd.Timestamp(end))]
    col = "cashback" if currency == "uah" else "cashback_usd"
    acc = st[st[col].notna()]
    by_period = (acc.assign(period=acc["date"].dt.to_period(freq)).groupby("period")[col].sum()
                 .rename("amount").rename_axis("period").reset_index())
    wd = st[st["merchant"].astype(str).str.startswith(WITHDRAWAL)]
    wd_amount = wd["bank_amount"] if currency == "uah" else wd["bank_amount"] / wd["usd_rate"]
    if "merchant" in tx:
        spendee = tx[(tx["kind"] == "income") & tx["merchant"].astype(str).str.startswith(WITHDRAWAL)]
    else:
        spendee = tx.iloc[0:0]
    spendee = spendee[(spendee["date"] >= pd.Timestamp(start)) & (spendee["date"] <= pd.Timestamp(end))]
    return Cashback(by_period, float(acc[col].sum()), float(wd_amount.sum()), len(wd),
                    float(spendee[f"amount_{currency}"].sum()), len(spendee))


# ---------- currency exchanges ----------

def exchange_summary(exchanges: pd.DataFrame, tx: pd.DataFrame, start, end, wallets=(),
                     currency: str = "uah") -> pd.DataFrame:
    """Exchanges between own wallets by direction: count, amount sent, result vs NBU and as a share.

    Negative result = lost compared with the NBU rate. A wallet filter keeps exchanges with either side in it.
    """
    cols = ["direction", "count", "volume", "result", "rate"]
    if exchanges is None or exchanges.empty:
        return pd.DataFrame(columns=cols)
    ex = exchanges[(exchanges["date"] >= pd.Timestamp(start)) & (exchanges["date"] <= pd.Timestamp(end))]
    if wallets:
        ex = ex[ex["from_wallet"].isin(wallets) | ex["to_wallet"].isin(wallets)]
    if ex.empty:
        return pd.DataFrame(columns=cols)
    out_legs = tx[(tx["type"] == "Outgoing Transfer") & tx["transfer_pair"].isin(ex["transfer_pair"])]
    volume = out_legs.set_index("transfer_pair")[f"amount_{currency}"].abs()
    ex = ex.assign(volume=ex["transfer_pair"].map(volume),
                   direction=ex["sent_currency"] + " → " + ex["received_currency"])
    out = (ex.groupby("direction").agg(count=("volume", "size"), volume=("volume", "sum"),
                                       result=(f"result_{currency}", "sum")).reset_index())
    out["rate"] = out["result"] / out["volume"].where(out["volume"] > 0)
    return out.sort_values("volume", ascending=False).reset_index(drop=True)[cols]


# ---------- charity ----------

CHARITY = "Charity"


def charity_by_period(rows_all_categories: pd.DataFrame, currency: str, freq: str) -> pd.DataFrame:
    """Donations (category Charity) per period and as a share of that period's income.

    Takes rows without the category filter, so income is complete.
    """
    col = f"amount_{currency}"
    r = rows_all_categories.assign(period=rows_all_categories["date"].dt.to_period(freq))
    give = r[(r["kind"] == "expense") & (r["category"] == CHARITY)].groupby("period")[col].sum().abs()
    income = r[r["kind"] == "income"].groupby("period")[col].sum()
    if give.empty:
        return pd.DataFrame(columns=["period", "amount", "count", "income", "share"])
    count = r[(r["kind"] == "expense") & (r["category"] == CHARITY)].groupby("period").size()
    full = pd.period_range(give.index.min(), give.index.max(), freq=freq)
    out = pd.DataFrame({"amount": give.reindex(full, fill_value=0.0), "count": count.reindex(full, fill_value=0),
                        "income": income.reindex(full, fill_value=0.0)})
    out["share"] = out["amount"] / out["income"].where(out["income"] > 0)
    return out.rename_axis("period").reset_index()
