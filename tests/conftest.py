"""Small synthetic Spendee exports and NBU rates for tests (no personal data)."""

from __future__ import annotations

from pathlib import Path

import pytest

from findash.config import EXAMPLES_DIR, Settings

HEADER = 'Date,Wallet,Type,"Category name",Amount,Currency,Note,Labels,Author\n'
RATES_HEADER = 'Дата,Час,Код цифровий,Код літерний,Кількість одиниць,Назва валюти,"Офіційний курс гривні, грн",Примітка\n'


def write_rates(path: Path, rows: list[tuple[str, str, float]]) -> None:
    """rows: (dd.mm.yyyy, USD|EUR, rate)."""
    lines = [f"{d},00.00,{'840' if c == 'USD' else '978'},{c},1,x,{r},\n" for d, c, r in rows]
    path.write_text(RATES_HEADER + "".join(lines), encoding="utf-8")


def make_settings(
    tmp_path: Path,
    wallets: dict[str, str],
    rates: list[tuple[str, str, float]],
    reference_dir: Path = EXAMPLES_DIR,
) -> Settings:
    spendee = tmp_path / "spendee"
    spendee.mkdir()
    for name, body in wallets.items():
        (spendee / f"{name}.csv").write_text(HEADER + body, encoding="utf-8")
    rates_file = tmp_path / "rates.csv"
    write_rates(rates_file, rates)
    return Settings(
        spendee_dir=spendee,
        rates_file=rates_file,
        cache_dir=tmp_path / "cache",
        timezone="Europe/Kyiv",
        reference_dir=reference_dir,
    )


@pytest.fixture
def basic_rates():
    days = ["09.03.2024", "10.03.2024", "11.03.2024", "12.03.2024"]
    return [(d, "USD", 40.0) for d in days] + [(d, "EUR", 44.0) for d in days]
