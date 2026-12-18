"""Number formatting in Ukrainian style: "1 216 056 грн", "$29 948", "1,2 млн грн"."""

from __future__ import annotations

import math

NBSP = " "  # keeps "1 216 056" on one line


def _group(value: float, decimals: int = 0) -> str:
    text = f"{abs(value):,.{decimals}f}".replace(",", NBSP).replace(".", ",")
    return ("-" if value < 0 else "") + text


def money(value: float | None, currency: str, compact: bool = False) -> str:
    """currency: "uah" or "usd"."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "-"
    if compact and abs(value) >= 1_000_000:
        number = _group(value / 1_000_000, 1) + f"{NBSP}млн"
    elif compact and abs(value) >= 10_000:
        number = _group(value / 1_000, 0) + f"{NBSP}тис."
    else:
        number = _group(value)
    if currency == "usd":
        return ("-$" + number[1:]) if number.startswith("-") else "$" + number
    return f"{number}{NBSP}грн"


def signed_money(value: float, currency: str, compact: bool = False) -> str:
    """Money with "+" in front of a gain: "+1 200 грн", "-300 грн", "0 грн"."""
    return ("+" if value > 0 else "") + money(value, currency, compact=compact)


def kpi_money(value: float | None, currency: str, signed: bool = False) -> str:
    """The big number of a KPI card, the same rule on every page: from a million it is short
    ("5,4 млн грн"), below that exact ("456 686 грн")."""
    big = value is not None and not (isinstance(value, float) and math.isnan(value))
    compact = big and abs(value) >= 1_000_000
    text = money(value, currency, compact=compact)
    return ("+" + text) if signed and big and value > 0 else text


def percent(value: float | None, signed: bool = False, decimals: int = 0) -> str:
    """ "28%"; ``decimals=1`` gives "0,4%" for small shares that would round to 0%."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "-"
    text = _group(value * 100, decimals) + "%"
    return ("+" + text) if signed and value > 0 else text


# Standard Ukrainian month abbreviations, the same on every page.
MONTHS = ["січ", "лют", "бер", "квіт", "трав", "черв", "лип", "серп", "вер", "жовт", "лист", "груд"]


def month_label(ts, with_year: bool = True) -> str:
    """ "квіт 2024" (or just "квіт")."""
    return f"{MONTHS[ts.month - 1]} {ts.year}" if with_year else MONTHS[ts.month - 1]


def month_ticks(months) -> tuple[list[int], list[str]]:
    """Positions and labels for a horizontal month axis that stays readable on long periods.

    Up to 12 months every month is labelled, up to 36 - every quarter (січ, квіт, лип,
    жовт), longer - only the years (at each January). The year is written under the
    month name on the first label and on each January, so labels stay short.
    """
    months = list(months)
    n = len(months)
    if n > 36:
        idx = [i for i, m in enumerate(months) if m.month == 1]
        return idx, [str(months[i].year) for i in idx]
    step = 1 if n <= 12 else 3
    idx = [i for i, m in enumerate(months) if (m.month - 1) % step == 0]
    if step > 1 and (not idx or idx[0] >= 2):
        idx.insert(0, 0)  # the first month gets a label unless a quarter starts right after it
    shown_year = {months[idx[0]].year} if idx else set()
    text = []
    for k, i in enumerate(idx):
        m = months[i]
        with_year = k == 0 or m.month == 1 or m.year not in shown_year
        shown_year.add(m.year)
        text.append(f"{MONTHS[m.month - 1]}<br>{m.year}" if with_year else MONTHS[m.month - 1])
    return idx, text
