"""Reading and cleaning Spendee exports."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from .quality import ERROR, INFO, WARNING, QualityReport

SPENDEE_COLUMNS = [
    "Date",
    "Wallet",
    "Type",
    "Category name",
    "Amount",
    "Currency",
    "Note",
    "Labels",
    "Author",
]
KNOWN_TYPES = {"Income", "Expense", "Incoming Transfer", "Outgoing Transfer"}
TRANSFER_TYPES = {"Incoming Transfer", "Outgoing Transfer"}
NO_CATEGORY = "Без категорії"
TEXT_COLUMNS = ["Wallet", "Type", "Category name", "Currency", "Note", "Labels", "Author"]


def read_spendee(spendee_dir: Path, report: QualityReport) -> pd.DataFrame:
    """Read every *.csv in the folder into one raw table (one file per wallet)."""
    files = sorted(Path(spendee_dir).glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"У папці {spendee_dir} немає CSV-файлів Spendee")
    frames = []
    for path in files:
        frame = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
        missing = [c for c in SPENDEE_COLUMNS if c not in frame.columns]
        if missing:
            report.add(
                ERROR,
                "missing_columns",
                f"У файлі Spendee {path.name} бракує колонок: {', '.join(missing)}",
                hint="Файл пропущено. Зроби експорт зі Spendee ще раз.",
            )
            continue
        frames.append(frame[SPENDEE_COLUMNS].assign(source_file=path.name))
    raw = (
        pd.concat(frames, ignore_index=True)
        if frames
        else pd.DataFrame(columns=SPENDEE_COLUMNS + ["source_file"])
    )
    report.stats["Файлів Spendee"] = len(files)
    return raw


ID_COLUMNS = ["Date", "Wallet", "Type", "Category name", "Amount", "Currency", "Note"]


def _transaction_ids(raw: pd.DataFrame) -> pd.Series:
    """A stable id from the raw text of the row (before trimming), so it survives re-exports."""
    keys = raw[ID_COLUMNS[0]].astype(str)
    for col in ID_COLUMNS[1:]:
        keys = keys + "|" + raw[col].astype(str)
    return pd.Series(
        [hashlib.sha1(k.encode("utf-8")).hexdigest()[:12] for k in keys], index=raw.index
    )


def clean_transactions(raw: pd.DataFrame, timezone: str, report: QualityReport) -> pd.DataFrame:
    """Trim text, parse dates and amounts, add the local date and a stable id."""
    df = raw.copy()

    # 1. Whitespace around text values ("Salary " -> "Salary").
    for col in TEXT_COLUMNS:
        stripped = df[col].str.strip()
        changed = df.loc[stripped != df[col], col]
        if col not in ("Note", "Labels") and len(changed):
            values = sorted({repr(v) for v in changed})
            report.add(
                INFO,
                "trimmed_spaces",
                f"Обрізано пробіли в колонці {col}: {len(changed)} рядків",
                values,
            )
        df[col] = stripped

    # 2. Dates: ISO in UTC -> local (Kyiv) date, as agreed with Max.
    ts = pd.to_datetime(df["Date"], utc=True, errors="coerce")
    bad = df.loc[ts.isna(), "Date"]
    if len(bad):
        # A row without a date fits no period and no exchange rate: report it and leave it out.
        report.add(
            ERROR,
            "bad_date",
            f"У {len(bad)} рядках Spendee не вдалося прочитати дату",
            hint="Ці рядки пропущено. Перевір їх у Spendee і зроби експорт ще раз.",
            details=sorted(set(bad))[:50],
        )
        keep = ts.notna()
        df, raw, ts = df[keep], raw[keep], ts[keep]
    df["timestamp_utc"] = ts
    local = ts.dt.tz_convert(timezone)
    df["date"] = local.dt.tz_localize(None).dt.normalize()
    shifted = (ts.dt.tz_localize(None).dt.normalize() != df["date"]).sum()
    report.stats["Рядків, у яких київська дата відрізняється від UTC"] = int(shifted)

    # 3. Amounts.
    df["amount"] = pd.to_numeric(df["Amount"], errors="coerce")
    bad = df.loc[df["amount"].isna(), "Amount"]
    if len(bad):
        report.add(
            ERROR,
            "bad_amount",
            f"У {len(bad)} рядках Spendee не вдалося прочитати суму",
            sorted(set(bad))[:50],
            hint="Перевір суми цих транзакцій у Spendee.",
        )

    # 4. Types and signs.
    unknown = sorted(set(df["Type"]) - KNOWN_TYPES)
    if unknown:
        report.add(
            ERROR,
            "unknown_type",
            "У Spendee є невідомий тип транзакції",
            unknown,
            hint="Очікуються лише Income, Expense, Incoming Transfer і Outgoing Transfer.",
        )
    expected_sign = df["Type"].map(
        {"Income": 1, "Incoming Transfer": 1, "Expense": -1, "Outgoing Transfer": -1}
    )
    wrong_sign = df[(expected_sign * df["amount"]) < 0]
    if len(wrong_sign):
        report.add(
            WARNING,
            "unexpected_sign",
            f"Сума з неправильним знаком: {len(wrong_sign)} транзакцій",
            hint="Витрата має бути з мінусом, дохід - з плюсом. Перевір ці транзакції в Spendee.",
            details=[f"{r.Date} {r.Wallet} {r.Type} {r.Amount}" for r in wrong_sign.itertuples()],
        )

    # 5. Tidy columns.
    df = df.rename(
        columns={
            "Wallet": "wallet",
            "Type": "type",
            "Category name": "category",
            "Currency": "currency",
            "Note": "note",
            "Labels": "labels_raw",
        }
    )
    df["category"] = df["category"].replace("", pd.NA)
    # Income or an expense without a category still counts in the totals, so it gets a visible
    # name in every breakdown by category (transfers keep no category).
    no_cat = df["category"].isna() & df["type"].isin(["Income", "Expense"])
    if no_cat.any():
        report.add(
            WARNING,
            "no_category",
            f"Доходи чи витрати без категорії: {int(no_cat.sum())}",
            hint=f'На дашборді вони в категорії "{NO_CATEGORY}". Признач категорію в Spendee.',
            details=[f"{r.Date} {r.wallet} {r.type} {r.Amount}" for r in df[no_cat].itertuples()],
        )
        df.loc[no_cat, "category"] = NO_CATEGORY
    df["note"] = df["note"].replace("", pd.NA)
    df["is_transfer"] = df["type"].isin(TRANSFER_TYPES)
    df["id"] = _transaction_ids(raw)

    dup = df[df["id"].duplicated(keep=False)]
    if len(dup):
        report.add(
            WARNING,
            "duplicates",
            f"Повністю однакові транзакції: {len(dup)}",
            hint="Якщо це випадковий дубль - видали зайву в Spendee. Якщо це справді дві однакові покупки - "
            "нічого робити не треба.",
            details=[f"{r.Date} {r.wallet} {r.type} {r.Amount}" for r in dup.itertuples()],
        )
        df["id"] = df["id"] + "-" + df.groupby("id").cumcount().astype(str)

    columns = [
        "id",
        "timestamp_utc",
        "date",
        "wallet",
        "type",
        "category",
        "amount",
        "currency",
        "note",
        "labels_raw",
        "is_transfer",
        "source_file",
    ]
    return df[columns].sort_values("timestamp_utc", kind="stable").reset_index(drop=True)


def explode_labels(df: pd.DataFrame, report: QualityReport) -> pd.DataFrame:
    """One row per (transaction, label). "Coffee ,Taxi" -> "Coffee", "Taxi"."""
    has = df[df["labels_raw"].fillna("") != ""][["id", "labels_raw"]]
    messy = has[has["labels_raw"].str.contains(r"\s,|,\s", regex=True)]
    if len(messy):
        report.add(
            INFO,
            "label_spaces",
            f"Обрізано пробіли біля ком у тегах: {len(messy)} рядків",
            sorted(set(messy["labels_raw"])),
        )
    pairs = has.assign(label=has["labels_raw"].str.split(",")).explode("label")
    pairs["label"] = pairs["label"].str.strip()
    pairs = pairs[pairs["label"] != ""].drop_duplicates(["id", "label"])
    return pairs[["id", "label"]].reset_index(drop=True)
