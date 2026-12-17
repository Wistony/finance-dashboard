"""Matching Spendee transactions to synthetic Monobank statements."""

from __future__ import annotations

import dataclasses

import pandas as pd
from conftest import make_settings

from findash.mono import attach_merchants, read_mono_statements
from findash.pipeline import build
from findash.quality import QualityReport

ST_HEADER = (
    '"Дата i час операції","Деталі операції",MCC,"Сума в валюті картки (UAH)",'
    '"Сума в валюті операції",Валюта,Курс,"Сума комісій (UAH)","Сума кешбеку (UAH)",'
    '"Залишок після операції"\n'
)


def write_statement(folder, rows):
    """rows: (dd.mm.yyyy hh:mm:ss, merchant, mcc, amount[, cashback])."""
    folder.mkdir(exist_ok=True)
    body = "".join(
        f'"{r[0]}","{r[1]}",{r[2]},{r[3]},{r[3]},UAH,—,—,{r[4] if len(r) > 4 else "—"},0\n'
        for r in rows
    )
    (folder / "statement.csv").write_text(ST_HEADER + body, encoding="utf-8")


def tx(rows):
    """rows: (utc iso, wallet, amount)."""
    return pd.DataFrame(
        {
            "timestamp_utc": pd.to_datetime([r[0] for r in rows], utc=True),
            "wallet": [r[1] for r in rows],
            "amount": [r[2] for r in rows],
        }
    )


def test_matches_same_amount_and_nearest_time(tmp_path):
    write_statement(
        tmp_path / "st",
        [
            ("10.03.2024 09:00:00", "Bean Bar", 5814, -90.0),  # 07:00 UTC
            ("10.03.2024 18:00:00", "Bean Bar", 5814, -90.0),  # 16:00 UTC
            ("11.03.2024 12:00:00", "City Metro", 4111, -8.0),
        ],
    )
    report = QualityReport()
    st = read_mono_statements(tmp_path / "st", "Europe/Kyiv", report)
    t = tx(
        [
            ("2024-03-10T17:30:00+00:00", "Mono", -90.0),  # closest: 18:00 Kyiv line
            ("2024-03-10T08:00:00+00:00", "Mono", -90.0),  # gets the 09:00 line
            ("2024-03-11T10:30:00+00:00", "Cash", -8.0),
        ]
    )  # other wallet: never matched
    out = attach_merchants(t, st, "Mono", report)
    assert list(out["merchant"].fillna("-")) == ["Bean Bar", "Bean Bar", "-"]
    assert out.loc[0, "bank_time"] == pd.Timestamp("2024-03-10T16:00:00+00:00")
    assert out.loc[1, "bank_time"] == pd.Timestamp("2024-03-10T07:00:00+00:00")
    assert out.loc[0, "mcc"] == 5814


def test_outside_window_or_other_amount_is_not_matched(tmp_path):
    write_statement(
        tmp_path / "st",
        [
            ("01.03.2024 10:00:00", "Shop", 5411, -100.0),
            ("10.03.2024 10:00:00", "Shop", 5411, -100.5),
        ],
    )
    report = QualityReport()
    st = read_mono_statements(tmp_path / "st", "Europe/Kyiv", report)
    out = attach_merchants(tx([("2024-03-10T08:00:00+00:00", "Mono", -100.0)]), st, "Mono", report)
    assert out["merchant"].isna().all()


def test_missing_folder_is_skipped(tmp_path):
    report = QualityReport()
    st = read_mono_statements(tmp_path / "nope", "Europe/Kyiv", report)
    out = attach_merchants(tx([("2024-03-10T08:00:00+00:00", "Mono", -1.0)]), st, "Mono", report)
    assert st.empty and out["merchant"].isna().all()
    assert report.by_code("no_mono_statements")


def test_pipeline_adds_merchant(tmp_path, basic_rates):
    settings = make_settings(
        tmp_path, {"mono": "2024-03-10T08:00:00+00:00,Mono,Expense,Food,-90,UAH,,,A\n"}, basic_rates
    )
    write_statement(tmp_path / "st", [("10.03.2024 09:55:00", "Bean Bar", 5814, -90.0)])
    settings = dataclasses.replace(settings, mono_statements_dir=tmp_path / "st")
    data = build(settings)
    assert data.transactions.loc[0, "merchant"] == "Bean Bar"


def test_overlapping_files_are_not_double_counted(tmp_path):
    rows = [
        ("10.03.2024 09:00:00", "Bean Bar", 5814, -90.0),
        ("10.03.2024 09:00:00", "Bean Bar", 5814, -90.0),
    ]
    write_statement(tmp_path / "st", rows)
    (tmp_path / "st" / "copy.csv").write_text(
        (tmp_path / "st" / "statement.csv").read_text(encoding="utf-8"), encoding="utf-8"
    )
    st = read_mono_statements(tmp_path / "st", "Europe/Kyiv", QualityReport())
    assert len(st) == 2  # two equal payments in one file stay, the copy in another file is skipped


def test_cashback_is_read_and_kept_on_the_dataset(tmp_path, basic_rates):
    settings = make_settings(
        tmp_path, {"mono": "2024-03-10T08:00:00+00:00,Mono,Expense,Food,-90,UAH,,,A\n"}, basic_rates
    )
    write_statement(
        tmp_path / "st",
        [
            ("10.03.2024 09:55:00", "Bean Bar", 5814, -90.0, 0.9),
            ("11.03.2024 12:00:00", "Shop", 5411, -10.0),
        ],
    )
    data = build(dataclasses.replace(settings, mono_statements_dir=tmp_path / "st"))
    st = data.mono_statements
    assert st["cashback"].tolist()[0] == 0.9 and pd.isna(
        st["cashback"].tolist()[1]
    )  # "—" = no cashback
    assert data.transactions["kind"].eq("income").sum() == 0  # never added to income


def test_dataset_without_statements_has_empty_table(tmp_path, basic_rates):
    data = build(
        make_settings(
            tmp_path,
            {"card": "2024-03-10T08:00:00+00:00,Card,Expense,Food,-9,UAH,,,A\n"},
            basic_rates,
        )
    )
    assert data.mono_statements.empty
