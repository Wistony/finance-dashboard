"""Calculations for the "Динаміка" page: how income, expenses and savings change over time.

Every function takes income/expense rows (transfers already excluded, as from
``metrics.filter_tx``) and ``currency`` ("uah" or "usd"). Amounts are positive.

Rolling numbers (12 months) and year-over-year comparisons look at history
before the selected period, so callers pass the rows of the whole history
(with the category, wallet and one-off filters applied) and cut the result
to the period afterwards.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .metrics import category_change, monthly, totals


def last_full_month(last_date) -> pd.Timestamp:
    """Start of the last month that the data covers completely."""
    last_date = pd.Timestamp(last_date).normalize()
    month = last_date.replace(day=1)
    is_month_end = (last_date + pd.Timedelta(days=1)).day == 1
    return month if is_month_end else month - pd.DateOffset(months=1)


# ---------------------------------------------------------------- cumulative net


def cumulative_net(rows: pd.DataFrame, currency: str) -> pd.DataFrame:
    """Monthly net and its running total from the first month of ``rows``.

    This is "накопичене нетто", not an account balance: opening balances are unknown.
    """
    out = monthly(rows, currency)
    if out.empty:
        return out.assign(cumulative=pd.Series(dtype=float))
    out["cumulative"] = out["net"].cumsum()
    return out


@dataclass
class CumulativeSummary:
    end: float
    peak: float
    peak_month: pd.Timestamp
    since_peak: float  # end - peak (0 or negative)
    negative_months: int
    months: int


def cumulative_summary(cum: pd.DataFrame) -> CumulativeSummary | None:
    if cum.empty:
        return None
    peak_idx = cum["cumulative"].idxmax()
    end = float(cum["cumulative"].iloc[-1])
    peak = float(cum.loc[peak_idx, "cumulative"])
    return CumulativeSummary(
        end, peak, cum.loc[peak_idx, "month"], end - peak, int((cum["net"] < 0).sum()), len(cum)
    )


# ---------------------------------------------------------------- rolling 12 months


def rolling_12m(rows: pd.DataFrame, currency: str, last_date, window: int = 12) -> pd.DataFrame:
    """Income and expenses over the last ``window`` months, for every complete month.

    Columns: month, income, expense (sums over the window ending in that month),
    ratio (expense / income), savings_rate (net / income), income_growth and
    expense_growth (the window vs the same window a year earlier).
    A window is only filled when the data covers all of it; the partial last
    month is left out.
    """
    cols = [
        "month",
        "income",
        "expense",
        "ratio",
        "savings_rate",
        "income_growth",
        "expense_growth",
    ]
    m = monthly(rows, currency)
    end = last_full_month(last_date)
    if m.empty:
        return pd.DataFrame(columns=cols)
    m = m[m["month"] <= end]
    if m.empty:
        return pd.DataFrame(columns=cols)
    m = m.set_index("month").reindex(pd.date_range(m["month"].min(), end, freq="MS")).fillna(0.0)
    inc = m["income"].rolling(window, min_periods=window).sum()
    exp = m["expense"].rolling(window, min_periods=window).sum()
    out = pd.DataFrame({"month": m.index, "income": inc.values, "expense": exp.values})
    out["ratio"] = out["expense"] / out["income"].where(out["income"] > 0)
    out["savings_rate"] = (out["income"] - out["expense"]) / out["income"].where(out["income"] > 0)
    out["income_growth"] = _growth(out["income"], window)
    out["expense_growth"] = _growth(out["expense"], window)
    return out.dropna(subset=["income"]).reset_index(drop=True)[cols]


def _growth(series: pd.Series, lag: int) -> pd.Series:
    before = series.shift(lag)
    return series / before.where(before > 0) - 1


# ---------------------------------------------------------------- year over year


def year_window(year: int, last_date) -> tuple[pd.Timestamp, pd.Timestamp]:
    """1 January of ``year`` to the same day of year as ``last_date`` (29.02 -> 28.02)."""
    last_date = pd.Timestamp(last_date).normalize()
    day = min(last_date.day, 28) if last_date.month == 2 and last_date.day == 29 else last_date.day
    return pd.Timestamp(year=year, month=1, day=1), pd.Timestamp(
        year=year, month=last_date.month, day=day
    )


def year_over_year(rows: pd.DataFrame, currency: str, years, last_date, first_date) -> pd.DataFrame:
    """Income, expenses, net and savings rate per year over the same span of every year.

    The span is 1 January to the day of the last data (e.g. 01.01-14.12), so a
    year that is not over yet is compared fairly with the years before it.
    Years whose span starts before the data does are left out (they'd look smaller).
    Growth columns compare with the year before, when that year is in the table.
    """
    first_date = pd.Timestamp(first_date).normalize()
    data = []
    for year in sorted(set(years)):
        start, end = year_window(year, last_date)
        if start < first_date:
            continue
        t = totals(
            rows[(rows["date"] >= start) & (rows["date"] < end + pd.Timedelta(days=1))], currency
        )
        data.append(
            {
                "year": year,
                "start": start,
                "end": end,
                "income": t.income,
                "expense": t.expense,
                "net": t.net,
                "savings_rate": t.savings_rate,
            }
        )
    out = pd.DataFrame(
        data, columns=["year", "start", "end", "income", "expense", "net", "savings_rate"]
    )
    prev = out.set_index("year")
    for col in ("income", "expense"):
        before = out["year"].map(lambda y, c=col: prev[c].get(y - 1))
        out[f"{col}_growth"] = out[col] / before.where(before > 0) - 1
    return out


# ---------------------------------------------------------------- seasonality

MIN_MONTHS_FOR_INDEX = 6


@dataclass
class Seasonality:
    expense: pd.DataFrame  # years x 1..12, NaN where the data doesn't cover the month
    index: pd.DataFrame  # month / mean month of the same year (1.0 = an average month)
    average: pd.Series  # mean index per calendar month over the complete years (may be empty)
    complete_years: list[int]
    partial: set[tuple[int, int]]  # (year, month) covered only partly


def seasonality(rows: pd.DataFrame, currency: str, years, first_date, last_date) -> Seasonality:
    """Expenses by year x month and each month relative to the average month of its year.

    Months the data doesn't cover fully (before the first or after the last date)
    are not counted in the year's average; the partial current month is kept
    but marked.
    """
    first = pd.Timestamp(first_date).normalize()
    last = pd.Timestamp(last_date).normalize()
    years = sorted(set(years))
    m = monthly(rows, currency)
    by_month = dict(zip(m["month"], m["expense"])) if not m.empty else {}
    expense = pd.DataFrame(index=years, columns=range(1, 13), dtype=float)
    partial: set[tuple[int, int]] = set()
    full_end = last_full_month(last)
    for y in years:
        for mo in range(1, 13):
            month = pd.Timestamp(year=y, month=mo, day=1)
            # a month that starts before the data does would look too small
            if month < first or month > last:
                continue
            expense.loc[y, mo] = by_month.get(month, 0.0)
            if month > full_end:
                partial.add((y, mo))
    full = expense.copy()
    for y, mo in partial:
        full.loc[y, mo] = float("nan")
    # a year with only a few months has no meaningful "average month"
    enough = full.notna().sum(axis=1) >= MIN_MONTHS_FOR_INDEX
    means = full.mean(axis=1).where(enough)
    # a partial month is not comparable with whole months: amount shown, no index
    index = full.div(means.where(means > 0), axis=0)
    complete = [y for y in years if full.loc[y].notna().all()]
    average = index.loc[complete].mean(axis=0) if complete else pd.Series(dtype=float)
    return Seasonality(expense, index, average, complete, partial)


# ---------------------------------------------------------------- biggest changes


def biggest_changes(
    rows: pd.DataFrame, currency: str, year: int, last_date, n: int = 5
) -> pd.DataFrame:
    """Expense categories that changed most: ``year`` vs the year before, over the same span.

    Returns up to ``n`` increases and ``n`` decreases (largest first), with
    columns category, current, previous, change.
    """
    start, end = year_window(year, last_date)
    p_start, p_end = year_window(year - 1, last_date)
    cur = rows[(rows["date"] >= start) & (rows["date"] < end + pd.Timedelta(days=1))]
    prev = rows[(rows["date"] >= p_start) & (rows["date"] < p_end + pd.Timedelta(days=1))]
    ch = category_change(cur, prev, currency)
    if ch.empty:
        return ch
    up = ch[ch["change"] > 0].nlargest(n, "change")
    down = ch[ch["change"] < 0].nsmallest(n, "change")
    return pd.concat([up, down]).reset_index(drop=True)
