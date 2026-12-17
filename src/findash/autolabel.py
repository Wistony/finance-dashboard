"""Labels added outside Spendee, from local files that Max approves.

``label_overrides.csv`` - labels Max approved for specific transactions:

    date_utc,wallet,amount,label,replaces,comment
    2024-03-10T13:00:00+00:00,Card,-90.0,Coffee,,approved 2024-03-12

A transaction is found by its Spendee date (UTC, as in the export), wallet and
amount. ``replaces`` (optional) is a label to take off the same transaction.

``label_rules.csv`` - rules for new transactions, only patterns Max approved:

    label,merchant,note_contains,category,min_amount,max_amount,comment
    Coffee,Bean Bar,,Restaurant,,,

A rule labels an expense that has no label yet. ``merchant`` is the bank
merchant from the Mono statement (exact, case ignored), ``note_contains`` a
piece of the Spendee note (case ignored); a rule needs at least one of them.
``category`` and the amount range (absolute value, in the transaction
currency) narrow it. The first matching rule wins.

Every label in the result says where it came from: ``source`` is ``spendee``,
``override`` or ``rule``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .quality import ERROR, INFO, WARNING, QualityReport

OVERRIDE_COLUMNS = ["date_utc", "wallet", "amount", "label", "replaces", "comment"]
RULE_COLUMNS = [
    "label",
    "merchant",
    "note_contains",
    "category",
    "min_amount",
    "max_amount",
    "comment",
]


def read_csv_optional(path: Path, columns: list[str], report: QualityReport) -> pd.DataFrame:
    """A reference CSV that may be missing (then empty). Missing columns are an error."""
    if not Path(path).exists():
        return pd.DataFrame(columns=columns)
    table = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    missing = [c for c in columns if c not in table.columns]
    if missing:
        report.add(
            ERROR,
            "bad_reference_columns",
            f"У довіднику {Path(path).name} бракує колонок: {', '.join(missing)}",
            hint="Файл не використано. Напиши Claude, щоб він перевірив довідник тегів.",
        )
        return pd.DataFrame(columns=columns)
    return table[columns].apply(lambda s: s.str.strip())


def apply_overrides(
    tx: pd.DataFrame, labels: pd.DataFrame, overrides: pd.DataFrame, report: QualityReport
) -> pd.DataFrame:
    """Add approved labels (and take off replaced ones). Returns id, label, source."""
    labels = labels.assign(source=labels.get("source", "spendee"))
    if overrides.empty:
        return labels
    when = pd.to_datetime(overrides["date_utc"], utc=True, errors="coerce")
    amount = pd.to_numeric(overrides["amount"], errors="coerce")
    bad = overrides[when.isna() | amount.isna() | (overrides["label"] == "")]
    if len(bad):
        report.add(
            ERROR,
            "bad_override",
            f"У погоджених тегах не вдалося прочитати {len(bad)} рядків",
            hint="Ці рядки пропущено. Напиши Claude, щоб він перевірив ці теги.",
            details=[f"{r.date_utc} {r.wallet} {r.amount} {r.label}" for r in bad.itertuples()],
        )
    ov = overrides.assign(when=when, amt=amount).drop(bad.index)
    keys = tx[["id", "timestamp_utc", "wallet", "amount"]].rename(columns={"amount": "tx_amount"})
    hits = ov.reset_index().merge(
        keys, left_on=["when", "wallet"], right_on=["timestamp_utc", "wallet"]
    )
    hits = hits[(hits["amt"] - hits["tx_amount"]).abs() < 0.005]
    lost = ov.loc[~ov.index.isin(hits["index"])]
    if len(lost):
        report.add(
            WARNING,
            "override_no_match",
            f"Погоджені теги, для яких не знайшлося транзакції: {len(lost)}",
            hint="Мабуть, транзакцію змінили чи видалили в Spendee, тож тег не додано. "
            "Напиши Claude, щоб він оновив ці теги.",
            details=[f"{r.date_utc} {r.wallet} {r.amount} {r.label}" for r in lost.itertuples()],
        )
    many = hits["index"].value_counts()
    if (many > 1).any():
        report.add(
            WARNING,
            "override_many",
            "Один погоджений тег підходить до кількох однакових транзакцій",
            hint="Тег додано до всіх них. Перевір, чи це правильно.",
            details=[
                f"{ov.loc[i, 'date_utc']} {ov.loc[i, 'wallet']} {ov.loc[i, 'amount']}"
                for i in many[many > 1].index
            ],
        )
    drop = hits[hits["replaces"] != ""][["id", "replaces"]].rename(columns={"replaces": "label"})
    gone = set(zip(drop["id"], drop["label"]))
    labels = labels[[pair not in gone for pair in zip(labels["id"], labels["label"])]]
    added = hits[["id", "label"]].assign(source="override")
    out = pd.concat([labels, added], ignore_index=True).drop_duplicates(
        ["id", "label"], keep="first"
    )
    report.stats["Погоджених тегів з label_overrides.csv"] = len(out) - len(labels)
    if len(drop):
        report.add(INFO, "override_replaced", f"Замінено тегів за label_overrides.csv: {len(drop)}")
    return out.reset_index(drop=True)


def apply_rules(
    tx: pd.DataFrame, labels: pd.DataFrame, rules: pd.DataFrame, report: QualityReport
) -> pd.DataFrame:
    """Label unlabeled expenses that match an approved rule. Returns id, label, source."""
    if rules.empty:
        return labels
    free = tx[(tx["type"] == "Expense") & ~tx["id"].isin(labels["id"])]
    merchant = free["merchant"] if "merchant" in free else pd.Series(pd.NA, index=free.index)
    merchant = merchant.fillna("").str.strip().str.casefold()
    note = free["note"].fillna("").str.casefold()
    size = free["amount"].abs()
    taken = pd.Series(False, index=free.index)
    added = []
    for n, rule in enumerate(rules.itertuples(), start=2):
        if not rule.label or not (rule.merchant or rule.note_contains):
            report.add(
                ERROR,
                "bad_label_rule",
                f"Правило тегів у рядку {n} неповне",
                hint="Напиши Claude, щоб він виправив правила тегів.",
            )
            continue
        low, high = (
            pd.to_numeric(v.replace(",", "."), errors="coerce") if v else None
            for v in (rule.min_amount, rule.max_amount)
        )
        if (rule.min_amount and pd.isna(low)) or (rule.max_amount and pd.isna(high)):
            report.add(
                ERROR,
                "bad_label_rule",
                f"Правило тегів у рядку {n}: сума не число ({rule.min_amount!r}, {rule.max_amount!r})",
                hint="Напиши Claude, щоб він виправив суми в правилах тегів.",
            )
            continue
        mask = ~taken
        if rule.merchant:
            mask &= merchant == rule.merchant.casefold()
        if rule.note_contains:
            mask &= note.str.contains(rule.note_contains.casefold(), regex=False)
        if rule.category:
            mask &= free["category"] == rule.category
        if low is not None:
            mask &= size >= low - 0.005
        if high is not None:
            mask &= size <= high + 0.005
        taken |= mask
        added.append(
            pd.DataFrame({"id": free.loc[mask, "id"], "label": rule.label, "source": "rule"})
        )
    new = (
        pd.concat(added, ignore_index=True)
        if added
        else pd.DataFrame(columns=["id", "label", "source"])
    )
    if len(new):
        counts = new["label"].value_counts()
        report.stats["Міток з правил label_rules.csv"] = len(new)
        report.add(
            INFO,
            "rule_labels",
            f"Правила додали теги {len(new)} транзакціям без тегів",
            [f"{label}: {count}" for label, count in counts.items()],
        )
    return pd.concat([labels, new], ignore_index=True)
