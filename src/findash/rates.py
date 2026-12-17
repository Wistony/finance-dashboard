"""NBU exchange rates and currency conversion.

Rules (agreed in the project instructions):
- UAH -> USD: amount_UAH / USD rate on the transaction date.
- USD/EUR -> UAH: amount × rate on the transaction date.
- EUR -> USD: through UAH, using rates of the same day.
- No rate on the date: take the nearest available date (on a tie, the earlier
  one), flag the transaction and warn, listing the dates without a rate.
- A currency missing from the rates file is never converted: the row is left
  without UAH/USD amounts and reported.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .quality import ERROR, WARNING, QualityReport

DATE_COL = "Дата"
CODE_COL = "Код літерний"
UNITS_COL = "Кількість одиниць"
RATE_COL = "Офіційний курс гривні, грн"


def read_rates(path: Path, report: QualityReport) -> pd.DataFrame:
    """Return a long table: date, currency, rate (UAH per 1 unit)."""
    raw = pd.read_csv(path, dtype=str, encoding="utf-8-sig")
    missing = [c for c in (DATE_COL, CODE_COL, UNITS_COL, RATE_COL) if c not in raw.columns]
    if missing:
        raise ValueError(f"У файлі курсів немає колонок: {', '.join(missing)}")
    rates = pd.DataFrame(
        {
            "date": pd.to_datetime(raw[DATE_COL].str.strip(), format="%d.%m.%Y", errors="coerce"),
            "currency": raw[CODE_COL].str.strip(),
            "rate": pd.to_numeric(raw[RATE_COL].str.strip(), errors="coerce")
            / pd.to_numeric(raw[UNITS_COL].str.strip(), errors="coerce"),
        }
    )
    bad = rates[rates[["date", "rate"]].isna().any(axis=1)]
    if len(bad):
        report.add(
            ERROR,
            "bad_rate_row",
            f"У файлі курсів НБУ не вдалося прочитати {len(bad)} рядків",
            hint="Ці рядки пропущено. Напиши Claude, щоб він перевірив файл курсів НБУ.",
        )
        rates = rates.drop(bad.index)
    dups = rates[rates.duplicated(["date", "currency"], keep=False)]
    if len(dups):
        report.add(
            WARNING,
            "duplicate_rate",
            f"У файлі курсів НБУ кілька курсів на одну дату: {len(dups)} рядків",
            hint="Взято перший курс. Напиши Claude, щоб він прибрав дублі в курсах.",
            details=sorted({f"{d:%d.%m.%Y} {c}" for d, c in zip(dups["date"], dups["currency"])}),
        )
        rates = rates.drop_duplicates(["date", "currency"], keep="first")
    for cur, grp in rates.groupby("currency"):
        report.stats[f"Курси {cur}"] = (
            f"{grp['date'].min():%d.%m.%Y} - {grp['date'].max():%d.%m.%Y}, {len(grp)} днів"
        )
    return rates.sort_values(["currency", "date"]).reset_index(drop=True)


def lookup_rates(dates: pd.Series, currency: str, rates: pd.DataFrame) -> pd.DataFrame:
    """Rate for each date: exact if present, else the nearest date (tie -> earlier).

    Returns columns rate and rate_date, aligned with ``dates``.
    """
    table = rates[rates["currency"] == currency].sort_values("date")
    if table.empty:
        return pd.DataFrame({"rate": np.nan, "rate_date": pd.NaT}, index=dates.index)
    known_dates = table["date"].to_numpy(dtype="datetime64[D]")
    values = table["rate"].to_numpy()
    known = known_dates.astype("int64")  # days since epoch
    wanted = dates.to_numpy(dtype="datetime64[D]").astype("int64")
    far = np.int64(10**9)

    right = np.searchsorted(known, wanted, side="left")  # first known date >= wanted
    left = np.clip(right - 1, 0, len(known) - 1)  # last known date < wanted
    right_c = np.clip(right, 0, len(known) - 1)
    exact = (right < len(known)) & (known[right_c] == wanted)
    dist_left = np.where(right > 0, wanted - known[left], far)
    dist_right = np.where(right < len(known), known[right_c] - wanted, far)
    pick = np.where(exact, right_c, np.where(dist_left <= dist_right, left, right_c))
    return pd.DataFrame(
        {"rate": values[pick], "rate_date": pd.to_datetime(known_dates[pick])}, index=dates.index
    )


def convert(df: pd.DataFrame, rates: pd.DataFrame, report: QualityReport) -> pd.DataFrame:
    """Add amount_uah and amount_usd, plus rate details and the rate_fallback flag."""
    out = df.copy()
    usd = lookup_rates(out["date"], "USD", rates)
    out["usd_rate"] = usd["rate"]
    out["usd_rate_date"] = usd["rate_date"]
    out["uah_rate"] = np.nan  # UAH per 1 unit of the transaction currency
    out["uah_rate_date"] = pd.NaT
    is_uah = out["currency"] == "UAH"
    out.loc[is_uah, "uah_rate"] = 1.0
    out.loc[is_uah, "uah_rate_date"] = out.loc[is_uah, "date"]

    known = set(rates["currency"])
    if "USD" not in known:
        report.add(
            ERROR,
            "no_usd_rates",
            "У файлі курсів НБУ немає долара (USD)",
            hint="Суми в доларах не пораховано. Напиши Claude, щоб він оновив курси НБУ з USD.",
        )
    for cur in sorted(set(out["currency"]) - {"UAH"}):
        mask = out["currency"] == cur
        if cur not in known:
            rows = out[mask]
            report.add(
                ERROR,
                "unknown_currency",
                f"Валюти {cur} немає у файлі курсів НБУ: {mask.sum()} транзакцій не перераховано",
                hint=f"Напиши Claude, щоб він додав курси {cur} до курсів НБУ.",
                details=[
                    f"{r.date:%d.%m.%Y} {r.wallet} {r.amount} {cur}" for r in rows.itertuples()
                ],
            )
            continue
        own = lookup_rates(out.loc[mask, "date"], cur, rates)
        out.loc[mask, "uah_rate"] = own["rate"]
        out.loc[mask, "uah_rate_date"] = own["rate_date"]

    out["amount_uah"] = out["amount"] * out["uah_rate"]
    out["amount_usd"] = out["amount_uah"] / out["usd_rate"]
    out["rate_fallback"] = (
        out["usd_rate_date"].notna() & (out["usd_rate_date"] != out["date"])
    ) | (out["uah_rate_date"].notna() & (out["uah_rate_date"] != out["date"]))

    fallback = out[out["rate_fallback"]]
    if len(fallback):
        days = sorted(set(fallback["date"]))
        report.add(
            WARNING,
            "rate_fallback",
            f"У файлі курсів НБУ бракує {len(days)} дат(и)",
            hint=f"Для {len(fallback)} транзакцій взято курс найближчого дня. Напиши Claude, щоб він оновив курси НБУ.",
            details=[f"{d:%d.%m.%Y}" for d in days],
        )
    report.stats["Транзакцій із курсом не на свою дату"] = int(out["rate_fallback"].sum())
    return out
