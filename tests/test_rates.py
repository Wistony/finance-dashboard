import pandas as pd
import pytest

from findash.quality import QualityReport
from findash.rates import convert, lookup_rates, read_rates
from conftest import write_rates


def _rates(tmp_path, rows):
    path = tmp_path / "r.csv"
    write_rates(path, rows)
    return read_rates(path, QualityReport())


def test_exact_date_is_used(tmp_path):
    rates = _rates(tmp_path, [("01.01.2024", "USD", 38.0), ("02.01.2024", "USD", 39.0)])
    got = lookup_rates(pd.Series(pd.to_datetime(["2024-01-02"])), "USD", rates)
    assert got["rate"].iloc[0] == 39.0
    assert got["rate_date"].iloc[0] == pd.Timestamp("2024-01-02")


def test_missing_date_takes_nearest(tmp_path):
    rates = _rates(tmp_path, [("01.01.2024", "USD", 38.0), ("04.01.2024", "USD", 41.0)])
    got = lookup_rates(pd.Series(pd.to_datetime(["2024-01-03"])), "USD", rates)
    assert got["rate"].iloc[0] == 41.0  # 1 day to the 4th, 2 days to the 1st


def test_tie_takes_previous_date(tmp_path):
    rates = _rates(tmp_path, [("01.01.2024", "USD", 38.0), ("03.01.2024", "USD", 40.0)])
    got = lookup_rates(pd.Series(pd.to_datetime(["2024-01-02"])), "USD", rates)
    assert got["rate"].iloc[0] == 38.0


def test_dates_outside_the_file_use_the_edge(tmp_path):
    rates = _rates(tmp_path, [("01.01.2024", "USD", 38.0), ("02.01.2024", "USD", 39.0)])
    got = lookup_rates(pd.Series(pd.to_datetime(["2023-12-25", "2024-02-01"])), "USD", rates)
    assert list(got["rate"]) == [38.0, 39.0]


def _tx(currency, amount, date="2024-01-02"):
    return pd.DataFrame({"date": [pd.Timestamp(date)], "currency": [currency], "amount": [amount],
                         "wallet": ["W"]})


def test_conversion_rules(tmp_path):
    rates = _rates(tmp_path, [("02.01.2024", "USD", 40.0), ("02.01.2024", "EUR", 44.0)])
    tx = pd.concat([_tx("UAH", -400.0), _tx("USD", -10.0), _tx("EUR", -10.0)], ignore_index=True)
    out = convert(tx, rates, QualityReport())
    assert list(out["amount_uah"]) == pytest.approx([-400.0, -400.0, -440.0])
    assert list(out["amount_usd"]) == pytest.approx([-10.0, -10.0, -11.0])  # EUR -> USD via UAH
    assert not out["rate_fallback"].any()


def test_fallback_is_flagged_and_reported(tmp_path):
    rates = _rates(tmp_path, [("01.01.2024", "USD", 40.0)])
    report = QualityReport()
    out = convert(_tx("UAH", -400.0, "2024-01-05"), rates, report)
    assert out["rate_fallback"].iloc[0]
    issue = report.by_code("rate_fallback")[0]
    assert issue.details == ["05.01.2024"]


def test_unknown_currency_is_not_converted(tmp_path):
    rates = _rates(tmp_path, [("02.01.2024", "USD", 40.0)])
    report = QualityReport()
    out = convert(_tx("PLN", -100.0), rates, report)
    assert out["amount_uah"].isna().iloc[0]
    assert report.by_code("unknown_currency")
    assert report.has_errors
