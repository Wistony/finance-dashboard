"""Approved labels from label_overrides.csv (synthetic data only)."""

from __future__ import annotations

import pandas as pd

from findash.autolabel import OVERRIDE_COLUMNS, apply_overrides, read_csv_optional
from findash.quality import QualityReport

TX = pd.DataFrame({
    "id": ["a", "b", "c"],
    "timestamp_utc": pd.to_datetime(["2024-03-10T08:00:00+00:00", "2024-03-10T09:00:00+00:00",
                                     "2024-03-11T09:00:00+00:00"], utc=True),
    "wallet": ["Card", "Card", "Cash"],
    "amount": [-90.0, -200.0, -24.0],
})
LABELS = pd.DataFrame({"id": ["b"], "label": ["Friend"]})


def overrides(rows):
    return pd.DataFrame(rows, columns=OVERRIDE_COLUMNS)


def test_adds_and_replaces_labels():
    report = QualityReport()
    out = apply_overrides(TX, LABELS, overrides([
        ["2024-03-10T08:00:00+00:00", "Card", "-90", "Coffee", "", ""],
        ["2024-03-10T09:00:00+00:00", "Card", "-200.00", "Music", "Friend", ""],
    ]), report)
    got = sorted(zip(out["id"], out["label"], out["source"]))
    assert got == [("a", "Coffee", "override"), ("b", "Music", "override")]


def test_kyiv_offset_in_date_is_the_same_moment():
    out = apply_overrides(TX, LABELS, overrides([["2024-03-10T10:00:00+02:00", "Card", "-90", "Coffee", "", ""]]),
                          QualityReport())
    assert ("a", "Coffee") in set(zip(out["id"], out["label"]))


def test_unknown_transaction_is_reported_not_guessed():
    report = QualityReport()
    out = apply_overrides(TX, LABELS, overrides([["2024-03-10T08:00:00+00:00", "Card", "-91", "Coffee", "", ""]]),
                          report)
    assert len(out) == 1 and report.by_code("override_no_match")


def test_missing_file_means_no_overrides(tmp_path):
    table = read_csv_optional(tmp_path / "label_overrides.csv", OVERRIDE_COLUMNS, QualityReport())
    out = apply_overrides(TX, LABELS, table, QualityReport())
    assert list(out["source"]) == ["spendee"]
