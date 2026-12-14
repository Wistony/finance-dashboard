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


def percent(value: float | None, signed: bool = False) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "-"
    text = _group(value * 100, 0) + "%"
    return ("+" + text) if signed and value > 0 else text


def currency_label(currency: str) -> str:
    return "$" if currency == "usd" else "грн"
