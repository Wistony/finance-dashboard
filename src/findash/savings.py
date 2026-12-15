"""Calculations for "Де можна зекономити": where spending grew and what it would save to go back.

The input is the income/expense rows of the whole history with the category and wallet
filters applied (the function cuts the periods itself), the selected period, the label tables
from ``Dataset`` and the currency exchanges. Amounts are positive, ``currency`` is "uah" or "usd".

Rules (kept simple and honest):

- One-off expenses never count, whatever the one-off switch says: there's nothing to cut there.
- Categories in ``NEVER_CUT`` (family, gifts, charity) are never suggested.
- Categories in ``FIXED`` (rent and utilities) are only shown as context: a move or a new lease
  is a decision, not a habit.
- The baseline is the same span a year earlier for periods up to 12 months (so seasons do not
  distort it: summer is compared with last summer), otherwise the period of the same length right
  before. Both periods are compared per month (amount / covered days x 30.44), so a partial last month
  or a period that starts before the data does not distort the comparison.
- The possible saving of a growing item = how much more per month it costs now than before,
  i.e. what going back to the previous level would save. Nothing is guessed beyond that.
- An item that was paid in less than half of the baseline months is "new" (e.g. a car bought
  during the baseline): it has no fair baseline, so it is shown as a fact without an estimate.
- An item is listed when it grew by at least ``MIN_GROWTH`` (relative) and by at least
  ``MIN_SHARE`` of the average monthly expenses (absolute), so tiny noise is skipped.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .label_metrics import labeled_expenses
from .metrics import previous_period

DAYS_PER_MONTH = 365.25 / 12
NEVER_CUT = {"Family", "Gifts", "Charity"}
FIXED = {"Utilities & Rent"}
MIN_GROWTH = 0.15          # +15% per month or more
MIN_SHARE = 0.01           # and at least 1% of the average monthly expenses
MIN_PREVIOUS_COVERAGE = 0.5  # the previous period must be covered by data at least by half
MIN_BASELINE_MONTHS = 0.5  # share of baseline months with spending, else the item is "new"
OVERLAP_DAYS = 62          # a bundle and a service it includes paid within this many days = both active
YEAR_DAYS = 366
BILLING_MONTHS = (1, 3, 6, 12)  # billing periods a subscription can have
MAX_PAYMENT_GAP_DAYS = 400  # a longer gap between payments is a break, not a yearly plan
MIN_PERIOD_DAYS = 85       # about 3 months: one month alone is too noisy to compare


@dataclass(frozen=True)
class Level:
    """Spending of one item over one period, per month."""
    amount: float          # per month
    count: float           # purchases per month
    total: float           # whole period
    purchases: int         # whole period

    @property
    def check(self) -> float | None:
        return self.total / self.purchases if self.purchases else None


@dataclass
class Recommendation:
    kind: str                       # "growth", "overlap", "new", "context", "exchange"
    item: str                       # category or label name
    level: str                      # "category", "label", "subscription", "exchange"
    category: str | None
    now: Level | None = None
    before: Level | None = None
    saving: float | None = None     # per month; None = no estimate
    count_effect: float | None = None
    check_effect: float | None = None
    drivers: list[tuple[str, float]] = field(default_factory=list)  # (name, change per month)
    details: dict = field(default_factory=dict)

    @property
    def change(self) -> float | None:
        if self.now is None or self.before is None:
            return None
        return self.now.amount - self.before.amount

    @property
    def growth(self) -> float | None:
        if self.now is None or self.before is None or not self.before.amount:
            return None
        return self.now.amount / self.before.amount - 1


@dataclass
class Savings:
    recommendations: list[Recommendation]   # with a saving estimate, largest first
    notes: list[Recommendation]             # new spending, context, exchanges: facts without an estimate
    total: float                            # sum of the estimates, per month
    months_now: float
    months_before: float
    baseline: tuple[pd.Timestamp, pd.Timestamp]
    comparable: bool                        # False: period too short or baseline has too little data
    reason: str | None                      # "short" or "no_baseline" when not comparable
    monthly_expense: float                  # average monthly expenses now (one-offs excluded)


def covered_days(start, end, first_date, last_date) -> int:
    """Days of [start, end] that the data covers."""
    s = max(pd.Timestamp(start), pd.Timestamp(first_date).normalize())
    e = min(pd.Timestamp(end), pd.Timestamp(last_date).normalize())
    return max((e - s).days + 1, 0)


def baseline_period(start, end) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Same span a year earlier for periods up to a year, else the same length right before."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if end - start <= pd.Timedelta(days=YEAR_DAYS):
        return start - pd.DateOffset(years=1), end - pd.DateOffset(years=1)
    return previous_period(start, end)


def is_year_earlier(res: Savings) -> bool:
    """True when the baseline is the same span a year earlier (periods up to a year)."""
    b_start, b_end = res.baseline
    return b_end - b_start <= pd.Timedelta(days=YEAR_DAYS)


def _active_share(rows: pd.DataFrame, start, end) -> float:
    """Share of the calendar months of [start, end] with at least one payment."""
    months = pd.date_range(pd.Timestamp(start).replace(day=1), pd.Timestamp(end), freq="MS")
    if len(months) == 0:
        return 0.0
    return rows["month"].nunique() / len(months) if not rows.empty else 0.0


def _expenses(rows: pd.DataFrame) -> pd.DataFrame:
    out = rows[rows["kind"] == "expense"]
    if "is_one_off" in out:
        out = out[~out["is_one_off"].astype(bool)]
    return out


def _level(rows: pd.DataFrame, currency: str, months: float) -> Level:
    total = float(rows[f"amount_{currency}"].abs().sum())
    n = len(rows)
    if months <= 0:
        return Level(0.0, 0.0, total, n)
    return Level(total / months, n / months, total, n)


def _split(now: Level, before: Level) -> tuple[float | None, float | None]:
    """Change per month = more purchases (count effect) + pricier purchases (check effect), exactly."""
    if not now.purchases or not before.purchases:
        return None, None
    k1, k0 = now.check, before.check
    c1, c0 = now.count, before.count
    return (c1 - c0) * (k1 + k0) / 2, (k1 - k0) * (c1 + c0) / 2


def _is_growth(now: Level, before: Level, threshold: float) -> bool:
    change = now.amount - before.amount
    return before.amount > 0 and change >= threshold and change >= MIN_GROWTH * before.amount


def _changes(now: pd.DataFrame, before: pd.DataFrame, key: str, currency: str,
             m_now: float, m_before: float) -> pd.Series:
    """Change per month by ``key`` (e.g. label name or merchant), largest rise first."""
    col = f"amount_{currency}"
    a = now.groupby(key)[col].sum().abs() / m_now if m_now else pd.Series(dtype=float)
    b = before.groupby(key)[col].sum().abs() / m_before if m_before else pd.Series(dtype=float)
    out = a.sub(b, fill_value=0.0)
    return out.sort_values(ascending=False)


def _subcategory_labels(rows: pd.DataFrame, labels: pd.DataFrame, dictionary: pd.DataFrame) -> pd.DataFrame:
    lab = labeled_expenses(rows, labels, dictionary)
    lab = lab[lab["label_type"] == "subcategory"]
    return lab.drop_duplicates(["id", "name"])


def _category_drivers(cat: str, now: pd.DataFrame, before: pd.DataFrame, lab_now: pd.DataFrame,
                      lab_before: pd.DataFrame, currency: str, m_now: float, m_before: float,
                      n: int = 3) -> list[tuple[str, float]]:
    """What grew most inside a category: its subcategory labels, otherwise its merchants."""
    ch = _changes(lab_now[lab_now["category"] == cat], lab_before[lab_before["category"] == cat],
                  "name", currency, m_now, m_before)
    if ch.empty and "merchant" in now:
        ch = _changes(now[(now["category"] == cat) & now["merchant"].notna()],
                      before[(before["category"] == cat) & before["merchant"].notna()],
                      "merchant", currency, m_now, m_before)
    ch = ch[ch > 0].head(n)
    return [(str(k), float(v)) for k, v in ch.items()]


def payment_months(dates: pd.Series) -> int:
    """How many months one payment covers: 1 (monthly), 3, 6 or 12 (yearly).

    From the median gap between payments. Gaps over ``MAX_PAYMENT_GAP_DAYS`` are breaks in the
    subscription, not a billing period; without a usable gap the payment is taken as monthly.
    """
    days = pd.Series(sorted(set(pd.to_datetime(dates)))).diff().dt.days.dropna()
    days = days[days <= MAX_PAYMENT_GAP_DAYS]
    if days.empty:
        return 1
    months = float(days.median()) / DAYS_PER_MONTH
    return min(BILLING_MONTHS, key=lambda m: abs(m - months))


def subscription_overlaps(rows: pd.DataFrame, labels: pd.DataFrame, dictionary: pd.DataFrame,
                          currency: str, until, history: pd.DataFrame | None = None) -> list[Recommendation]:
    """A bundle (``includes`` in labels.csv) and a service it already includes, both paid lately.

    "Lately" = within ``OVERLAP_DAYS`` before ``until``. The saving per month is the last price of
    the included service divided by the months one payment covers (``payment_months`` over
    ``history``, all payments up to ``until``; a yearly payment is not a monthly saving).
    It may also be a switch from one to the other - the page says so.
    """
    if "includes" not in dictionary:
        return []
    def subscriptions(frame):
        lab = labeled_expenses(frame, labels, dictionary)
        return lab[lab["label_type"] == "subscription"].drop_duplicates(["id", "name"])
    lab = subscriptions(rows)
    until = pd.Timestamp(until).normalize()
    all_paid = subscriptions(history[history["date"] <= until]) if history is not None else lab
    recent = lab[lab["date"] > until - pd.Timedelta(days=OVERLAP_DAYS)]
    names = dict(zip(dictionary["label"], dictionary["name"]))
    out = []
    for row in dictionary[dictionary["includes"].fillna("").str.strip() != ""].itertuples():
        bundle = recent[recent["name"] == row.name]
        if bundle.empty:
            continue
        for inc in (s.strip() for s in str(row.includes).split(",")):
            inc_name = names.get(inc, inc)
            paid = recent[recent["name"] == inc_name]
            if paid.empty:
                continue
            last = paid.sort_values("date").iloc[-1]
            last_bundle = bundle.sort_values("date").iloc[-1]
            months = payment_months(all_paid[all_paid["name"] == inc_name]["date"])
            out.append(Recommendation(
                kind="overlap", item=inc_name, level="subscription", category=last["category"],
                saving=float(abs(last[f"amount_{currency}"])) / months,
                details={"bundle": row.name, "bundle_date": last_bundle["date"],
                         "bundle_price": float(abs(last_bundle[f"amount_{currency}"])),
                         "service_date": last["date"], "service_price": float(abs(last[f"amount_{currency}"])),
                         "months": months}))
    return out


def new_subscriptions(now: pd.DataFrame, before: pd.DataFrame, labels: pd.DataFrame,
                      dictionary: pd.DataFrame, currency: str, m_now: float) -> list[Recommendation]:
    """Subscriptions paid in the period and never in the period before (facts, no estimate)."""
    def subs(rows):
        lab = labeled_expenses(rows, labels, dictionary)
        return lab[lab["label_type"] == "subscription"].drop_duplicates(["id", "name"])
    a, b = subs(now), subs(before)
    out = []
    for name, grp in a.groupby("name"):
        if name in set(b["name"]):
            continue
        out.append(Recommendation(kind="new", item=str(name), level="subscription",
                                  category=grp["category"].mode().iloc[0],
                                  now=_level(grp, currency, m_now),
                                  details={"first": grp["date"].min(),
                                           "last_price": float(abs(grp.sort_values("date")
                                                                   [f"amount_{currency}"].iloc[-1]))}))
    return out


def exchange_losses(exchanges: pd.DataFrame, start, end, currency: str, months: float,
                    wallets=()) -> Recommendation | None:
    """Exchanges between own wallets in the period: result vs the NBU rate (negative = lost)."""
    if exchanges is None or exchanges.empty or months <= 0:
        return None
    ex = exchanges[(exchanges["date"] >= pd.Timestamp(start)) & (exchanges["date"] <= pd.Timestamp(end))]
    if wallets:
        ex = ex[ex["from_wallet"].isin(wallets) | ex["to_wallet"].isin(wallets)]
    if ex.empty:
        return None
    result = float(ex[f"result_{currency}"].sum())
    return Recommendation(kind="exchange", item="Обмін валют", level="exchange", category=None,
                          details={"result": result, "per_month": result / months, "count": len(ex)})


def savings(rows: pd.DataFrame, labels: pd.DataFrame, dictionary: pd.DataFrame,
            currency: str, start, end, first_date, last_date, exchanges: pd.DataFrame | None = None,
            wallets=()) -> Savings:
    """Everything the page shows. See the module docstring for the rules."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    p_start, p_end = baseline_period(start, end)
    current = rows[(rows["date"] >= start) & (rows["date"] <= end)]
    previous = rows[(rows["date"] >= p_start) & (rows["date"] <= p_end)]
    d_now = covered_days(start, end, first_date, last_date)
    d_before = covered_days(p_start, p_end, first_date, last_date)
    m_now, m_before = d_now / DAYS_PER_MONTH, d_before / DAYS_PER_MONTH
    full_before = ((pd.Timestamp(p_end) - pd.Timestamp(p_start)).days + 1) / DAYS_PER_MONTH
    reason = None
    if (end - start).days + 1 < MIN_PERIOD_DAYS:
        reason = "short"
    elif not (m_before > 0 and m_before >= MIN_PREVIOUS_COVERAGE * full_before):
        reason = "no_baseline"
    comparable = reason is None

    now, before = _expenses(current), _expenses(previous)
    monthly_expense = _level(now, currency, m_now).amount
    threshold = MIN_SHARE * monthly_expense
    recs: list[Recommendation] = []
    notes: list[Recommendation] = []

    if comparable and not now.empty:
        lab_now = _subcategory_labels(now, labels, dictionary)
        lab_before = _subcategory_labels(before, labels, dictionary)
        flagged = set()
        for cat, grp in now.groupby("category"):
            if cat in NEVER_CUT:
                continue
            a = _level(grp, currency, m_now)
            b = _level(before[before["category"] == cat], currency, m_before)
            if cat in FIXED:
                if a.amount - b.amount >= threshold:
                    notes.append(Recommendation("context", str(cat), "category", str(cat), a, b))
                continue
            if _active_share(before[before["category"] == cat], max(p_start, pd.Timestamp(first_date)),
                             p_end) < MIN_BASELINE_MONTHS:
                if a.amount >= threshold:
                    notes.append(Recommendation("new", str(cat), "category", str(cat), a, b))
                continue
            if _is_growth(a, b, threshold):
                ce, ke = _split(a, b)
                recs.append(Recommendation(
                    "growth", str(cat), "category", str(cat), a, b, a.amount - b.amount, ce, ke,
                    _category_drivers(cat, now, before, lab_now, lab_before, currency, m_now, m_before)))
                flagged.add(cat)
        # subcategory labels (e.g. coffee) inside categories that did not grow as a whole
        for name, grp in lab_now.groupby("name"):
            cat = grp["category"].mode().iloc[0]
            if cat in flagged or cat in NEVER_CUT or cat in FIXED:
                continue
            a = _level(grp, currency, m_now)
            b_rows = lab_before[lab_before["name"] == name]
            b = _level(b_rows, currency, m_before)
            if _active_share(b_rows, max(p_start, pd.Timestamp(first_date)), p_end) < MIN_BASELINE_MONTHS:
                if a.amount >= threshold:
                    notes.append(Recommendation("new", str(name), "label", str(cat), a, b))
                continue
            if _is_growth(a, b, threshold):
                ce, ke = _split(a, b)
                recs.append(Recommendation("growth", str(name), "label", str(cat), a, b,
                                           a.amount - b.amount, ce, ke))
        # a label inside a category that is already new or context says nothing more
        covered = {n.category for n in notes if n.level == "category"}
        notes = [n for n in notes if n.level == "category" or n.category not in covered]
        notes += new_subscriptions(now, before, labels, dictionary, currency, m_now)

    until = min(pd.Timestamp(end), pd.Timestamp(last_date))
    overlaps = subscription_overlaps(now, labels, dictionary, currency, until, _expenses(rows))
    recs += overlaps
    notes = [n for n in notes if not (n.level == "subscription" and n.item in {o.item for o in overlaps})]
    ex = exchange_losses(exchanges, start, end, currency, m_now, wallets)
    if ex is not None and ex.details["result"] < 0:
        notes.append(ex)

    recs.sort(key=lambda r: r.saving or 0.0, reverse=True)
    total = float(sum(r.saving or 0.0 for r in recs))
    return Savings(recs, notes, total, m_now, m_before, (p_start, p_end), comparable, reason,
                   monthly_expense)
