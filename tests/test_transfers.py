import pandas as pd

from findash.quality import QualityReport
from findash.transfers import pair_transfers


def _tx(rows):
    df = pd.DataFrame(
        rows, columns=["id", "timestamp_utc", "wallet", "type", "amount", "currency", "amount_uah"]
    )
    df["timestamp_utc"] = pd.to_datetime(df["timestamp_utc"], utc=True)
    df["date"] = df["timestamp_utc"].dt.tz_localize(None).dt.normalize()
    df["is_transfer"] = df["type"].str.contains("Transfer")
    df["amount_usd"] = df["amount_uah"] / 40
    return df


def test_same_currency_pair():
    df = _tx(
        [
            ("a", "2024-01-01T10:00:00Z", "Card", "Outgoing Transfer", -300.0, "UAH", -300.0),
            ("b", "2024-01-01T10:01:00Z", "Cash", "Incoming Transfer", 300.0, "UAH", 300.0),
        ]
    )
    out = pair_transfers(df, QualityReport())
    assert out["transfer_pair"].notna().all()
    assert list(out["transfer_counterparty"]) == ["Cash", "Card"]


def test_amount_mismatch_is_not_paired():
    df = _tx(
        [
            ("a", "2024-01-01T10:00:00Z", "Card", "Outgoing Transfer", -300.0, "UAH", -300.0),
            ("b", "2024-01-01T10:01:00Z", "Cash", "Incoming Transfer", 299.0, "UAH", 299.0),
        ]
    )
    report = QualityReport()
    out = pair_transfers(df, report)
    assert out["transfer_pair"].isna().all()
    assert report.by_code("unpaired_transfer")


def test_too_far_apart_is_not_paired():
    df = _tx(
        [
            ("a", "2024-01-01T10:00:00Z", "Card", "Outgoing Transfer", -300.0, "UAH", -300.0),
            ("b", "2024-01-05T10:00:00Z", "Cash", "Incoming Transfer", 300.0, "UAH", 300.0),
        ]
    )
    assert pair_transfers(df, QualityReport())["transfer_pair"].isna().all()


def test_cross_currency_exchange_is_paired():
    df = _tx(
        [
            ("a", "2024-01-01T10:00:00Z", "Card", "Outgoing Transfer", -4000.0, "UAH", -4000.0),
            ("b", "2024-01-01T10:00:30Z", "Savings", "Incoming Transfer", 98.0, "USD", 3920.0),
        ]
    )
    out = pair_transfers(df, QualityReport())
    assert out["transfer_pair"].notna().all()
    assert out["transfer_pair"].nunique() == 1
