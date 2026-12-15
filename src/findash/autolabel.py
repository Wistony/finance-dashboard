"""Labels added outside Spendee, from local files that Max approves.

``label_overrides.csv`` - labels Max approved for specific transactions:

    date_utc,wallet,amount,label,replaces,comment
    2024-03-10T13:00:00+00:00,Card,-90.0,Coffee,,approved 2024-03-12

A transaction is found by its Spendee date (UTC, as in the export), wallet and
amount. ``replaces`` (optional) is a label to take off the same transaction.

Every label in the result says where it came from: ``source`` is ``spendee``
or ``override``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .quality import ERROR, INFO, WARNING, QualityReport

OVERRIDE_COLUMNS = ["date_utc", "wallet", "amount", "label", "replaces", "comment"]


def read_csv_optional(path: Path, columns: list[str], report: QualityReport) -> pd.DataFrame:
    """A reference CSV that may be missing (then empty). Missing columns are an error."""
    if not Path(path).exists():
        return pd.DataFrame(columns=columns)
    table = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    missing = [c for c in columns if c not in table.columns]
    if missing:
        report.add(ERROR, "bad_reference_columns", f"У файлі {Path(path).name} немає колонок: {', '.join(missing)}")
        return pd.DataFrame(columns=columns)
    return table[columns].apply(lambda s: s.str.strip())


def apply_overrides(tx: pd.DataFrame, labels: pd.DataFrame, overrides: pd.DataFrame,
                    report: QualityReport) -> pd.DataFrame:
    """Add approved labels (and take off replaced ones). Returns id, label, source."""
    labels = labels.assign(source=labels.get("source", "spendee"))
    if overrides.empty:
        return labels
    when = pd.to_datetime(overrides["date_utc"], utc=True, errors="coerce")
    amount = pd.to_numeric(overrides["amount"], errors="coerce")
    bad = overrides[when.isna() | amount.isna() | (overrides["label"] == "")]
    if len(bad):
        report.add(ERROR, "bad_override", f"Не прочитано {len(bad)} рядків label_overrides.csv",
                   [f"{r.date_utc} {r.wallet} {r.amount} {r.label}" for r in bad.itertuples()])
    ov = overrides.assign(when=when, amt=amount).drop(bad.index)
    keys = tx[["id", "timestamp_utc", "wallet", "amount"]].rename(columns={"amount": "tx_amount"})
    hits = ov.reset_index().merge(keys, left_on=["when", "wallet"], right_on=["timestamp_utc", "wallet"])
    hits = hits[(hits["amt"] - hits["tx_amount"]).abs() < 0.005]
    lost = ov.loc[~ov.index.isin(hits["index"])]
    if len(lost):
        report.add(WARNING, "override_no_match", f"Погоджені мітки без транзакції в Spendee: {len(lost)}",
                   [f"{r.date_utc} {r.wallet} {r.amount} {r.label}" for r in lost.itertuples()])
    many = hits["index"].value_counts()
    if (many > 1).any():
        report.add(WARNING, "override_many", "Погоджена мітка підходить до кількох однакових транзакцій",
                   [f"{ov.loc[i, 'date_utc']} {ov.loc[i, 'wallet']} {ov.loc[i, 'amount']}" for i in many[many > 1].index])
    drop = hits[hits["replaces"] != ""][["id", "replaces"]].rename(columns={"replaces": "label"})
    gone = set(zip(drop["id"], drop["label"]))
    labels = labels[[pair not in gone for pair in zip(labels["id"], labels["label"])]]
    added = hits[["id", "label"]].assign(source="override")
    out = pd.concat([labels, added], ignore_index=True).drop_duplicates(["id", "label"], keep="first")
    report.stats["Погоджених міток з label_overrides.csv"] = len(out) - len(labels)
    if len(drop):
        report.add(INFO, "override_replaced", f"Замінено міток за label_overrides.csv: {len(drop)}")
    return out.reset_index(drop=True)
