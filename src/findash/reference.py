"""Reference files that Max edits by hand: wallets, labels, one-off expenses."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from .quality import ERROR, WARNING, QualityReport

LABEL_TYPES = {
    "subcategory",
    "subscription",
    "person",
    "merchant",
    "trip",
    "event",
    "income_source",
    "cashback",
    "hidden",
}
WALLET_ROLES = {"card", "cash", "savings", "business", "loan"}
_ONE_OFF_KEYS = "date, category, wallet, amount, note"


def read_wallets(path: Path, df: pd.DataFrame, report: QualityReport) -> pd.DataFrame:
    wallets = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    bad_roles = sorted(set(wallets["role"]) - WALLET_ROLES)
    if bad_roles:
        report.add(
            ERROR,
            "bad_wallet_role",
            "У довіднику гаманців є невідома роль гаманця",
            bad_roles,
            hint="Напиши Claude, щоб він виправив роль гаманця в довіднику.",
        )
    unknown = sorted(set(df["wallet"]) - set(wallets["wallet"]))
    if unknown:
        report.add(
            WARNING,
            "unknown_wallet",
            "У Spendee є гаманці, яких немає в довіднику гаманців",
            unknown,
            hint="Напиши Claude, щоб він додав їх у довідник гаманців.",
        )
    data_cur = df.groupby("wallet")["currency"].agg(lambda s: ", ".join(sorted(set(s))))
    for row in wallets.itertuples():
        if row.wallet in data_cur and data_cur[row.wallet] != row.currency:
            report.add(
                WARNING,
                "wallet_currency",
                f"Гаманець {row.wallet}: у Spendee валюта {data_cur[row.wallet]}, "
                f"а в довіднику гаманців - {row.currency}",
                hint="Перевір у Spendee, яка валюта правильна, і напиши Claude - він виправить довідник гаманців.",
            )
    return wallets


def read_labels(path: Path, labels: pd.DataFrame, report: QualityReport) -> pd.DataFrame:
    table = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    bad = sorted(set(table["type"]) - LABEL_TYPES)
    if bad:
        report.add(
            ERROR,
            "bad_label_type",
            "У словнику тегів є невідомий тип тегу",
            bad,
            hint="Напиши Claude, щоб він виправив тип цих тегів у довіднику.",
        )
    if "includes" not in table:  # optional: labels of services a bundle already includes
        table["includes"] = ""
    if "days" not in table:  # optional: how many days a trip or event really lasted
        table["days"] = ""
    days = pd.to_numeric(table["days"].replace("", pd.NA), errors="coerce")
    bad_days = sorted(table.loc[(table["days"] != "") & ~(days > 0), "label"])
    if bad_days:
        report.add(
            ERROR,
            "bad_label_days",
            "У словнику тегів неправильна кількість днів поїздки",
            bad_days,
            hint="Напиши Claude, щоб він виправив кількість днів у довіднику тегів (має бути ціле число більше 0 або порожньо).",
        )
    table["days"] = days.where(days > 0).astype("Int64")
    for col in ("start_date", "end_date"):
        table[col] = pd.to_datetime(
            table[col].replace("", pd.NA), format="%Y-%m-%d", errors="coerce"
        )
    unknown = sorted(set(labels["label"]) - set(table["label"]))
    if unknown:
        report.add(
            WARNING,
            "unknown_label",
            "У Spendee є нові теги, яких ще немає у словнику тегів",
            unknown,
            hint="Напиши Claude, щоб він додав їх у довідник тегів і визначив тип.",
        )
    unused = sorted(set(table["label"]) - set(labels["label"]))
    if unused:
        report.add(
            WARNING,
            "unused_label",
            "У словнику тегів є теги, яких немає в жодній транзакції",
            unused,
            hint="На цифри не впливає. Якщо тег перейменовано в Spendee або він більше не потрібен - "
            "напиши Claude, він оновить довідник тегів.",
        )
    return table


def read_one_offs(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return (yaml.safe_load(fh) or {}).get("one_offs", []) or []


def mark_one_offs(df: pd.DataFrame, rules: list[dict], report: QualityReport) -> pd.DataFrame:
    """Add is_one_off and one_off_name. Only expenses can be one-off."""
    out = df.copy()
    out["is_one_off"] = False
    out["one_off_name"] = pd.NA
    for rule in rules:
        name = rule.get("name", "?")
        match = rule.get("match") or {}
        if not match:
            report.add(
                ERROR,
                "bad_one_off",
                f"Разова витрата «{name}»: не вказано, як її знайти",
                hint="Напиши Claude, щоб він уточнив умови цієї разової витрати.",
            )
            continue
        mask = out["type"] == "Expense"
        for key, value in match.items():
            if key == "category":
                mask &= out["category"] == str(value)
            elif key == "date":
                mask &= out["date"] == pd.Timestamp(str(value))
            elif key == "wallet":
                mask &= out["wallet"] == str(value)
            elif key == "amount":
                mask &= (out["amount"] - float(value)).abs() < 0.005
            elif key == "note":
                mask &= out["note"].fillna("") == str(value)
            else:
                report.add(
                    ERROR,
                    "bad_one_off",
                    f"Разова витрата «{name}»: незрозуміла умова «{key}»",
                    hint="Напиши Claude, щоб він виправив умови цієї разової витрати.",
                )
                mask &= False
        if not mask.any():
            report.add(
                WARNING,
                "one_off_no_match",
                f"Разову витрату «{name}» не знайдено серед транзакцій",
                hint="Тому перемикач «Без разових» її не прибирає. Напиши Claude, щоб він звірив умови "
                "разової витрати з транзакцією в Spendee (дата, сума, категорія).",
            )
        already = mask & out["is_one_off"]
        if already.any():
            report.add(
                WARNING,
                "one_off_overlap",
                f"Разова витрата «{name}» знаходить ті самі транзакції, що й інша",
                hint="Спільні транзакції віднесено до першої з них. Напиши Claude, щоб він уточнив умови разових витрат.",
            )
        out.loc[mask & ~out["is_one_off"], "one_off_name"] = name
        out.loc[mask, "is_one_off"] = True
    report.stats["Разових витрат"] = int(out["is_one_off"].sum())
    return out
