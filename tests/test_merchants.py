"""Merchant spellings joined into one shop (synthetic names only)."""

import dataclasses
import shutil

import pandas as pd
import pytest
from conftest import make_settings
from test_mono import write_statement

from findash import habits as h
from findash.config import EXAMPLES_DIR
from findash.merchants import (
    PEOPLE_KEY,
    display_name,
    merchant_key,
    strip_service_words,
)
from findash.pipeline import build


@pytest.mark.parametrize("a, b", [
    ("Bean Bar 12", "BEAN-BAR"),                                        # digits and punctuation
    ("Регулярне поповнення «Фонд Сови»", "Поповнення «Фонд Сови»"),     # regular top-up of one jar
    ("Платіж Кошик", "Кошик"),                                           # bank prefix
    ("Щомісячний платіж Кошик", "Кошик"),
    ("Списання Кошик", "Кошик"),
    ("Кава Хата | на Подолі", "Кава Хата"),                              # branch
    ("Кава Хата", "Kava Khata"),                                         # Cyrillic = Latin
    ("Ромашка", "Romashka"),
    ("Ромашка", "ROMAShKA"),
    ("Сова", "SOVA 104"),
    ("Цукор", "TSUKOR"),
])
def test_same_shop(a, b):
    assert merchant_key(a) == merchant_key(b)


@pytest.mark.parametrize("a, b", [
    ("Поповнення «Фонд Сови»", "Поповнення «Фонд Лиса»"),   # different jars stay apart
    ("Поповнення «Фонд Сови»", "Фонд Сови"),                # a jar is not the shop
    ("Оплата за світло", "за світло"),                       # only known bank prefixes are dropped
    ("Corner Shop", "Corner Shop Two"),
])
def test_different_shops(a, b):
    assert merchant_key(a) != merchant_key(b)


def test_people_share_one_key():
    assert merchant_key("Anna K.") == merchant_key("1234****5678") == PEOPLE_KEY
    assert merchant_key("Anna-Maria K.") == merchant_key("Jean-luc B.") == PEOPLE_KEY
    assert merchant_key("Поповнення «Подарунок» від Anna K.") != PEOPLE_KEY


def test_display_name_drops_service_words():
    assert strip_service_words("Платіж Кошик") == "Кошик"
    assert strip_service_words("Кава Хата | на Подолі") == "Кава Хата"
    assert display_name(pd.Series(["Платіж Кошик", "Платіж Кошик", "Кошик 12"])) == "Кошик"
    assert display_name(pd.Series(["Регулярне поповнення «Фонд»", "Поповнення «Фонд»",
                                   "Поповнення «Фонд»"])) == "Поповнення «Фонд»"


RATES = [(f"{d:%d.%m.%Y}", c, 40.0) for d in pd.date_range("2024-03-01", "2024-03-31") for c in ("USD", "EUR")]
MONO = "".join(f"2024-03-{d}T08:00:00+00:00,Mono,Expense,Sport,-{a},UAH,,,A\n"
               for d, a in ((10, 100), (11, 50), (12, 30), (13, 20)))


def test_aliases_join_names_no_rule_can(tmp_path):
    ref = tmp_path / "ref"
    shutil.copytree(EXAMPLES_DIR, ref)
    settings = make_settings(tmp_path, {"mono": MONO}, RATES, reference_dir=ref)
    write_statement(tmp_path / "st", [
        ("10.03.2024 09:55:00", "FitClub", 7997, -100.0),
        ("11.03.2024 09:55:00", "Platizh FitClub Center 7", 7997, -50.0),
        ("12.03.2024 09:55:00", "FITCLUB CENTER", 7997, -30.0),
        ("13.03.2024 09:55:00", "Other Gym", 7997, -20.0),
    ])
    (settings.reference_dir / "merchant_aliases.csv").write_text(
        "merchant,same_as,comment\nFitClub Center,FitClub,\nPlatizh FitClub Center,FitClub,\nGone Shop,FitClub,\n",
        encoding="utf-8")
    data = build(dataclasses.replace(settings, mono_statements_dir=tmp_path / "st"))
    tx = data.transactions
    t = h.top_merchants(tx[tx["kind"] == "expense"], "uah").set_index("merchant")
    assert t.loc["FitClub", "count"] == 3 and t.loc["FitClub", "amount"] == 180.0
    assert t.loc["Other Gym", "count"] == 1
    assert set(tx["merchant"].dropna()) >= {"FITCLUB CENTER"}            # the bank name itself is kept
    warn = data.report.by_code("unused_merchant_alias")
    assert warn and warn[0].details == ["Gone Shop"]
