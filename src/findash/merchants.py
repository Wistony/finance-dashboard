"""Bank merchant names: one shop under many spellings.

The bank writes the same shop in different ways: "Ромашка" and "ROMASHKA", "Bean Bar"
and "BEAN-BAR 2", "Платіж Кошик" next to "Кошик", "Кава Хата | на Подолі" for one
branch of a chain, "Регулярне поповнення «Фонд»" next to "Поповнення «Фонд»".

``merchant_key`` joins spellings that are certainly one shop by a general rule:

- case, spaces, digits and punctuation are ignored (shop and terminal numbers);
- service prefixes of the bank are dropped: "Платіж", "Щомісячний платіж",
  "Списання", and "Регулярне" before "поповнення" (a regular top-up of the same jar);
- a branch after " | " is dropped ("Кава Хата | на Подолі" -> "Кава Хата");
- Cyrillic is transliterated, and Latin spellings are evened out
  (kh/h, y/i, j/i, x/ks, w/v, c/ts, doubled letters), so "Ромашка" = "ROMASHKA",
  "Цукор" = "TSUKOR", "Кава Хата" = "Kava Khata".

Payments to people (a card number or "Name S.") share the key ``PEOPLE_KEY``.

Pairs that no rule can tell apart ("FitClub Center" is "FitClub") are
joined by an optional local reference file ``merchant_aliases.csv``
(columns: merchant, same_as, comment). It is personal and stays out of git.
"""

from __future__ import annotations

import re

import pandas as pd

from .quality import WARNING, QualityReport

PEOPLE_KEY = "people"
ALIAS_COLUMNS = ["merchant", "same_as", "comment"]

# "Name S." or "Anna-Maria S." as the bank shows a person
_PERSON = re.compile(
    r"[A-ZА-ЯІЇЄҐ][a-zа-яіїєґ'’]+(?:-[A-ZА-ЯІЇЄҐ]?[a-zа-яіїєґ'’]+)* [A-ZА-ЯІЇЄҐ]\."
)
_PREFIX = re.compile(
    r"^(?:щомісячний\s+платіж|платіж|списання|регулярне(?=\s+поповнення))\s+", re.IGNORECASE
)
_BRANCH = re.compile(r"\s+\|\s+.*$")
_CYRILLIC = dict(
    zip(
        "абвгґдеєжзиіїйклмнопрстуфхцчшщьюя",
        [
            "a",
            "b",
            "v",
            "h",
            "g",
            "d",
            "e",
            "ie",
            "zh",
            "z",
            "y",
            "i",
            "i",
            "i",
            "k",
            "l",
            "m",
            "n",
            "o",
            "p",
            "r",
            "s",
            "t",
            "u",
            "f",
            "kh",
            "ts",
            "ch",
            "sh",
            "shch",
            "",
            "iu",
            "ia",
        ],
    )
)
_LATIN = [
    (re.compile(r"c(?!h)"), "ts"),
    ("kh", "h"),
    ("x", "ks"),
    ("w", "v"),
    ("y", "i"),
    ("j", "i"),
]


def strip_service_words(name: str) -> str:
    """The name without the bank's service prefix and branch: "Платіж Кошик" -> "Кошик"."""
    text = _PREFIX.sub("", str(name).strip())
    return _BRANCH.sub("", text).strip() or str(name).strip()


def merchant_key(name: str) -> str:
    """Spelling-insensitive key: "Equador Coffee", "equadorcoffee" and "EQUADOR-COFFEE 2" are one shop."""
    text = str(name).strip()
    if (
        re.search(r"\d{4}\*+\d{4}", text)
        or re.fullmatch(r"[\d*\s]+", text)
        or _PERSON.fullmatch(text)
    ):
        return PEOPLE_KEY
    lower = strip_service_words(text).lower()
    latin = "".join(_CYRILLIC.get(ch, ch) for ch in lower)
    for pattern, repl in _LATIN:
        latin = (
            pattern.sub(repl, latin)
            if isinstance(pattern, re.Pattern)
            else latin.replace(pattern, repl)
        )
    key = re.sub(r"(.)\1+", r"\1", re.sub(r"[^a-z]", "", latin))
    return key or text


def display_name(variants: pd.Series) -> str:
    """The most common spelling, without service prefix, branch, phone or shop numbers."""
    names = variants.map(strip_service_words)
    name = names.value_counts().index[0]
    clean = re.sub(r"\s*\+?\d[\d\s-]{2,}\d", "", name)  # phone numbers
    clean = re.sub(r"[\s_#№-]+\d+$", "", clean).strip(" -_,")  # shop number at the end
    return clean or name


def apply_aliases(tx: pd.DataFrame, aliases: pd.DataFrame, report: QualityReport) -> pd.DataFrame:
    """Add ``merchant_name``: the bank merchant, or the name it is ``same_as`` in merchant_aliases.csv.

    Rows match by ``merchant_key``, so one line covers every spelling of a name.
    """
    out = tx.copy()
    merchant = (
        out["merchant"] if "merchant" in out else pd.Series(pd.NA, index=out.index, dtype="object")
    )
    out["merchant_name"] = merchant
    aliases = aliases[(aliases["merchant"] != "") & (aliases["same_as"] != "")]
    if aliases.empty or merchant.isna().all():
        return out
    target = {merchant_key(a): b for a, b in zip(aliases["merchant"], aliases["same_as"])}
    keys = merchant.dropna().map(merchant_key)
    hit = keys[keys.isin(target.keys())]
    out.loc[hit.index, "merchant_name"] = hit.map(target)
    unused = sorted(a for a in aliases["merchant"] if merchant_key(a) not in set(keys))
    if unused:
        report.add(
            WARNING,
            "unused_merchant_alias",
            "У довіднику продавців є назви, яких немає у виписках Mono",
            unused,
            hint="На цифри не впливає. Якщо продавця більше немає, напиши Claude - він оновить довідник продавців.",
        )
    return out
