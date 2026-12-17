"""Builds the clean tables the dashboard reads.

from findash.pipeline import build
data = build()
data.transactions   # one row per transaction, with amount_uah / amount_usd
data.report.to_text()
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .autolabel import (
    OVERRIDE_COLUMNS,
    RULE_COLUMNS,
    apply_overrides,
    apply_rules,
    read_csv_optional,
)
from .config import Settings, load_settings
from .gmail import Gmail, build_gmail
from .label_layer import apply_merchant_labels, attach_label_names, drop_hidden
from .loading import clean_transactions, explode_labels, read_spendee
from .merchants import ALIAS_COLUMNS, apply_aliases
from .mono import attach_merchants, read_mono_statements
from .quality import QualityReport
from .rates import convert, lookup_rates, read_rates
from .reference import mark_one_offs, read_labels, read_one_offs, read_wallets
from .silpo import Silpo, build_silpo
from .transfers import pair_transfers


@dataclass
class Dataset:
    transactions: pd.DataFrame  # all rows, transfers included (filter with is_transfer)
    labels: pd.DataFrame  # id, label, source (spendee / override / rule) - one row per label
    label_dictionary: pd.DataFrame
    wallets: pd.DataFrame
    one_off_rules: list[dict]
    report: QualityReport
    # Mono card statement lines (bank_time, date, merchant, mcc, bank_amount, cashback, usd_rate,
    # cashback_usd); empty without statements
    mono_statements: pd.DataFrame = field(default_factory=pd.DataFrame)
    silpo: Silpo = field(default_factory=Silpo)  # Silpo receipts; empty without them
    gmail: Gmail = field(default_factory=Gmail)  # receipts, tickets, bookings from e-mails


def build(settings: Settings | None = None) -> Dataset:
    settings = settings or load_settings()
    report = QualityReport()

    raw = read_spendee(settings.spendee_dir, report)
    tx = clean_transactions(raw, settings.timezone, report)
    labels = explode_labels(tx, report)

    statements = pd.DataFrame()
    if settings.mono_statements_dir is not None:
        statements = read_mono_statements(settings.mono_statements_dir, settings.timezone, report)
        tx = attach_merchants(tx, statements, settings.mono_wallet, report)

    rates = read_rates(settings.rates_file, report)
    tx = convert(tx, rates, report)
    if not statements.empty:
        # Cashback is accrued in UAH; for the USD view use the NBU rate of the bank date.
        statements = statements.assign(
            date=statements["bank_time"].dt.tz_localize(None).dt.normalize()
        )
        statements["usd_rate"] = lookup_rates(statements["date"], "USD", rates)["rate"]
        statements["cashback_usd"] = statements["cashback"] / statements["usd_rate"]
    tx = pair_transfers(tx, report)

    ref = settings.reference_dir
    for name in ("wallets.csv", "labels.csv", "one_offs.yaml"):
        if not (ref / name).exists():
            raise FileNotFoundError(
                f"Немає довідника {ref / name}. Скопіюй шаблон з config/examples і заповни його."
            )
    wallets = read_wallets(ref / "wallets.csv", tx, report)
    aliases = read_csv_optional(ref / "merchant_aliases.csv", ALIAS_COLUMNS, report)
    tx = apply_aliases(tx, aliases, report)
    tx = tx.merge(
        wallets[["wallet", "role"]].rename(columns={"role": "wallet_role"}), on="wallet", how="left"
    )
    roles = dict(zip(wallets["wallet"], wallets["role"]))
    tx["is_loan"] = tx["is_transfer"] & (
        (tx["wallet_role"] == "loan") | tx["transfer_counterparty"].map(roles).eq("loan")
    )

    overrides = read_csv_optional(ref / "label_overrides.csv", OVERRIDE_COLUMNS, report)
    labels = apply_overrides(tx, labels, overrides, report)
    rules_table = read_csv_optional(ref / "label_rules.csv", RULE_COLUMNS, report)
    labels = apply_rules(tx, labels, rules_table, report)
    label_dictionary = read_labels(ref / "labels.csv", labels, report)
    labels = drop_hidden(labels, label_dictionary)
    tx = apply_merchant_labels(tx, labels, label_dictionary)
    tx = attach_label_names(tx, labels, label_dictionary)
    rules = read_one_offs(ref / "one_offs.yaml")
    tx = mark_one_offs(tx, rules, report)

    tx["kind"] = tx["type"].map({"Income": "income", "Expense": "expense"}).fillna("transfer")
    tx["month"] = tx["date"].dt.to_period("M").dt.to_timestamp()

    silpo = build_silpo(
        settings.silpo_dir, ref, statements, tx, rates, settings.silpo_merchant, report
    )
    gmail = build_gmail(settings.gmail_dir, statements, tx, rates, settings.timezone, report)

    report.stats = {
        "Транзакцій": len(tx),
        "Період": f"{tx['date'].min():%d.%m.%Y} - {tx['date'].max():%d.%m.%Y}",
        "Гаманців": tx["wallet"].nunique(),
        **report.stats,
    }
    return Dataset(tx, labels, label_dictionary, wallets, rules, report, statements, silpo, gmail)


def save_cache(data: Dataset, settings: Settings | None = None) -> None:
    settings = settings or load_settings()
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    data.transactions.to_parquet(settings.cache_dir / "transactions.parquet", index=False)
    data.labels.to_parquet(settings.cache_dir / "transaction_labels.parquet", index=False)
    (settings.cache_dir / "quality_report.txt").write_text(
        data.report.to_text(max_details=1000), encoding="utf-8"
    )
