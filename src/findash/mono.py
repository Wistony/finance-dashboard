"""Monobank card statements: find the bank merchant and MCC for Spendee transactions.

Spendee entries of the Mono wallet were typed in by hand, so their time is
usually a few hours later than the bank time. A Spendee transaction is matched
to the statement line with exactly the same UAH amount and the closest bank
time inside a window (bank time from 72 hours before to 24 hours after the
Spendee time). Each statement line is used at most once.

Statements also keep the cashback Mono accrued per line ("Сума кешбеку (UAH)").
It is information only and is never added to income: a cashback withdrawal that
was recorded in Spendee is already income there.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .quality import ERROR, INFO, WARNING, QualityReport

COLUMNS = {
    "Дата i час операції": "bank_time",
    "Деталі операції": "merchant",
    "MCC": "mcc",
    "Сума в валюті картки (UAH)": "bank_amount",
}
CASHBACK_COLUMN = "Сума кешбеку (UAH)"  # optional: older statements may not have it
WINDOW_BEFORE = pd.Timedelta(hours=72)
WINDOW_AFTER = pd.Timedelta(hours=24)


def read_mono_statements(folder: Path, timezone: str, report: QualityReport) -> pd.DataFrame:
    """Read every *.csv statement in the folder. Missing folder -> empty table."""
    empty = pd.DataFrame(columns=[*COLUMNS.values(), "cashback"])
    files = sorted(Path(folder).glob("*.csv")) if Path(folder).is_dir() else []
    if not files:
        report.add(
            INFO, "no_mono_statements", f"Виписок Mono немає в {folder}: продавців не додано"
        )
        return empty
    frames = []
    for path in files:
        frame = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        missing = [c for c in COLUMNS if c not in frame.columns]
        if missing:
            report.add(
                ERROR,
                "mono_columns",
                f"У виписці Mono {path.name} бракує колонок: {', '.join(missing)}",
                hint="Файл пропущено. Завантаж виписку з Mono ще раз у форматі CSV.",
            )
            continue
        cashback = frame[CASHBACK_COLUMN] if CASHBACK_COLUMN in frame.columns else ""
        frames.append(
            frame[list(COLUMNS)].rename(columns=COLUMNS).assign(cashback=cashback, file=path.name)
        )
    if not frames:
        return empty
    st = pd.concat(frames, ignore_index=True)
    # Overlapping statements: a line already read from an earlier file is skipped.
    # Identical lines inside one file are kept (two equal payments can be real).
    content = [*COLUMNS.values(), "cashback"]
    seen_in = st.groupby(content, sort=False)["file"].transform("first")
    st = st[st["file"] == seen_in].drop(columns="file")
    st["bank_time"] = pd.to_datetime(st["bank_time"], format="%d.%m.%Y %H:%M:%S", errors="coerce")
    st["bank_time"] = st["bank_time"].dt.tz_localize(timezone, ambiguous="NaT", nonexistent="NaT")
    st["bank_amount"] = pd.to_numeric(st["bank_amount"], errors="coerce")
    st["mcc"] = pd.to_numeric(st["mcc"], errors="coerce").astype("Int64")
    st["cashback"] = pd.to_numeric(st["cashback"], errors="coerce")  # "—" (none) -> NaN
    bad = st["bank_time"].isna() | st["bank_amount"].isna()
    if bad.any():
        report.add(
            WARNING,
            "mono_bad_rows",
            f"У виписках Mono не вдалося прочитати {int(bad.sum())} рядків",
            hint="Ці рядки пропущено. Перевір, чи файли виписок не пошкоджені.",
        )
    st = st[~bad].reset_index(drop=True)
    report.stats["Рядків у виписках Mono"] = len(st)
    return st


def attach_merchants(
    tx: pd.DataFrame, statements: pd.DataFrame, wallet: str, report: QualityReport
) -> pd.DataFrame:
    """Add merchant, mcc, bank_time and bank_line (statement row) to transactions of the wallet."""
    out = tx.copy()
    out["merchant"] = pd.Series(pd.NA, index=out.index, dtype="object")
    out["mcc"] = pd.Series(pd.NA, index=out.index, dtype="Int64")
    out["bank_time"] = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns, UTC]")
    out["bank_line"] = pd.Series(pd.NA, index=out.index, dtype="Int64")  # row of ``statements``
    if statements.empty:
        return out
    ours = out[out["wallet"] == wallet][["timestamp_utc", "amount"]].copy()
    ours["key"] = ours["amount"].round(2)
    st = statements.assign(key=statements["bank_amount"].round(2), line=statements.index)
    pairs = ours.rename_axis("tx_i").reset_index().merge(st, on="key")
    diff = pairs["bank_time"].dt.tz_convert("UTC") - pairs["timestamp_utc"]
    pairs["gap"] = diff.abs()
    pairs = pairs[(diff >= -WINDOW_BEFORE) & (diff <= WINDOW_AFTER)]
    pairs = pairs.sort_values(["gap", "tx_i", "line"], kind="stable")
    used_tx, used_line, chosen = set(), set(), []
    for row in pairs.itertuples():
        if row.tx_i in used_tx or row.line in used_line:
            continue
        used_tx.add(row.tx_i)
        used_line.add(row.line)
        chosen.append(row)
    if chosen:
        idx = [r.tx_i for r in chosen]
        out.loc[idx, "merchant"] = [r.merchant for r in chosen]
        out.loc[idx, "mcc"] = pd.array([r.mcc for r in chosen], dtype="Int64")
        out.loc[idx, "bank_time"] = pd.to_datetime([r.bank_time for r in chosen], utc=True)
        out.loc[idx, "bank_line"] = pd.array([r.line for r in chosen], dtype="Int64")
    covered = ours[
        (ours["timestamp_utc"] >= statements["bank_time"].min() - WINDOW_AFTER)
        & (ours["timestamp_utc"] <= statements["bank_time"].max() + WINDOW_BEFORE)
    ]
    report.stats[f"Транзакцій {wallet}, знайдених у виписці"] = f"{len(chosen)} з {len(covered)}"
    return out
