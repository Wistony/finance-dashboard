from findash.dashboard.fmt import NBSP, money, percent


def test_money_uah():
    assert money(1216056.26, "uah") == f"1{NBSP}216{NBSP}056{NBSP}грн"


def test_money_usd_negative():
    assert money(-29948, "usd") == f"-$29{NBSP}948"


def test_money_compact():
    assert money(1_216_056, "uah", compact=True) == f"1,2{NBSP}млн{NBSP}грн"
    assert money(84_500, "uah", compact=True) == f"84{NBSP}тис.{NBSP}грн"


def test_missing_values():
    assert money(None, "uah") == "-"
    assert percent(None) == "-"


def test_percent():
    assert percent(0.333) == "33%"
    assert percent(0.18, signed=True) == "+18%"


def test_month_labels():
    import pandas as pd

    from findash.dashboard.fmt import month_label, month_label_short
    assert month_label(pd.Timestamp("2024-04-01")) == "кві 2024"
    assert month_label(pd.Timestamp("2024-04-01"), with_year=False) == "кві"
    assert month_label_short(pd.Timestamp("2024-04-01")) == "квіт 24"


def test_signed_money():
    from findash.dashboard.fmt import signed_money
    assert signed_money(1200, "uah").startswith("+1")
    assert signed_money(-300, "usd") == "-$300"
    assert signed_money(0, "uah") == "0\u00a0грн"
    assert "тис." in signed_money(25_000, "uah", compact=True)
