"""Reference files that Max edits by hand: wallets, labels, one-off expenses."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from .quality import ERROR, WARNING, QualityReport

LABEL_TYPES = {"subcategory", "subscription", "person", "merchant", "trip", "event", "income_source", "cashback"}
WALLET_ROLES = {"card", "cash", "savings", "business", "loan"}


def read_wallets(path: Path, df: pd.DataFrame, report: QualityReport) -> pd.DataFrame:
    wallets = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    bad_roles = sorted(set(wallets["role"]) - WALLET_ROLES)
    if bad_roles:
        report.add(ERROR, "bad_wallet_role", "Невідомі ролі гаманців у wallets.csv", bad_roles)
    unknown = sorted(set(df["wallet"]) - set(wallets["wallet"]))
    if unknown:
        report.add(WARNING, "unknown_wallet", "Гаманці, яких немає в wallets.csv (додай їх туди)", unknown)
    data_cur = df.groupby("wallet")["currency"].agg(lambda s: ", ".join(sorted(set(s))))
    for row in wallets.itertuples():
        if row.wallet in data_cur and data_cur[row.wallet] != row.currency:
            report.add(WARNING, "wallet_currency", f"Валюта гаманця {row.wallet} у даних: {data_cur[row.wallet]}, "
                       f"у wallets.csv: {row.currency}")
    return wallets


def read_labels(path: Path, labels: pd.DataFrame, report: QualityReport) -> pd.DataFrame:
    table = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    bad = sorted(set(table["type"]) - LABEL_TYPES)
    if bad:
        report.add(ERROR, "bad_label_type", "Невідомі типи міток у labels.csv", bad)
    if "includes" not in table:  # optional: labels of services a bundle already includes
        table["includes"] = ""
    if "days" not in table:  # optional: how many days a trip or event really lasted
        table["days"] = ""
    days = pd.to_numeric(table["days"].replace("", pd.NA), errors="coerce")
    bad_days = sorted(table.loc[(table["days"] != "") & ~(days > 0), "label"])
    if bad_days:
        report.add(ERROR, "bad_label_days", "Неправильна кількість днів (days) у labels.csv", bad_days)
    table["days"] = days.where(days > 0).astype("Int64")
    for col in ("start_date", "end_date"):
        table[col] = pd.to_datetime(table[col].replace("", pd.NA), format="%Y-%m-%d", errors="coerce")
    unknown = sorted(set(labels["label"]) - set(table["label"]))
    if unknown:
        report.add(WARNING, "unknown_label", "Нові мітки, яких немає в словнику labels.csv", unknown)
    unused = sorted(set(table["label"]) - set(labels["label"]))
    if unused:
        report.add(WARNING, "unused_label", "Мітки зі словника, яких немає в даних", unused)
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
            report.add(ERROR, "bad_one_off", f"Правило разових витрат без умов: {name}")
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
                report.add(ERROR, "bad_one_off", f"Невідома умова '{key}' у правилі: {name}")
                mask &= False
        if not mask.any():
            report.add(WARNING, "one_off_no_match", f"Правило разових витрат не знайшло жодної транзакції: {name}")
        already = mask & out["is_one_off"]
        if already.any():
            report.add(WARNING, "one_off_overlap", f"Правило '{name}' збігається з транзакціями іншого правила")
        out.loc[mask & ~out["is_one_off"], "one_off_name"] = name
        out.loc[mask, "is_one_off"] = True
    report.stats["Разових витрат"] = int(out["is_one_off"].sum())
    return out
