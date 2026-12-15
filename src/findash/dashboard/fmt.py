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


def percent(value: float | None, signed: bool = False) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "-"
    text = _group(value * 100, 0) + "%"
    return ("+" + text) if signed and value > 0 else text


# Overview and Dynamics: "січ 2024"; Expenses and Labels: "квіт 24" (narrow month columns).
MONTHS = ["січ", "лют", "бер", "кві", "тра", "чер", "лип", "сер", "вер", "жов", "лис", "гру"]
MONTHS_SHORT_YEAR = ["січ", "лют", "бер", "квіт", "трав", "черв", "лип", "серп", "вер", "жовт", "лист", "груд"]


def month_label(ts, with_year: bool = True) -> str:
    """"січ 2024" (or just "січ")."""
    return f"{MONTHS[ts.month - 1]} {ts.year}" if with_year else MONTHS[ts.month - 1]


def month_label_short(ts) -> str:
    """"квіт 24": month and two-digit year, for crowded axes."""
    return f"{MONTHS_SHORT_YEAR[ts.month - 1]} {ts.year % 100:02d}"
