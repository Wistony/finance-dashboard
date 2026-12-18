import pandas as pd

from findash.dashboard.fmt import NBSP, kpi_money, money, percent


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

    from findash.dashboard.fmt import month_label

    assert month_label(pd.Timestamp("2024-04-01")) == "квіт 2024"
    assert month_label(pd.Timestamp("2024-04-01"), with_year=False) == "квіт"


def test_signed_money():
    from findash.dashboard.fmt import signed_money

    assert signed_money(1200, "uah").startswith("+1")
    assert signed_money(-300, "usd") == "-$300"
    assert signed_money(0, "uah") == "0\u00a0грн"
    assert "тис." in signed_money(25_000, "uah", compact=True)


def test_month_ticks_short_period_labels_every_month():
    from findash.dashboard.fmt import month_ticks

    months = pd.date_range("2024-11-01", periods=4, freq="MS")
    idx, text = month_ticks(months)
    assert idx == [0, 1, 2, 3]
    assert text == ["лист<br>2024", "груд", "січ<br>2025", "лют"]


def test_month_ticks_two_years_labels_quarters():
    from findash.dashboard.fmt import month_ticks

    months = pd.date_range("2023-12-01", periods=24, freq="MS")
    idx, text = month_ticks(months)
    # груд 2023 sits right before a quarter start, so the axis starts at січ 2024
    assert idx == [1, 4, 7, 10, 13, 16, 19, 22]
    assert text == ["січ<br>2024", "квіт", "лип", "жовт", "січ<br>2025", "квіт", "лип", "жовт"]


def test_month_ticks_long_period_labels_years_only():
    from findash.dashboard.fmt import month_ticks

    months = pd.date_range("2022-12-01", periods=49, freq="MS")
    idx, text = month_ticks(months)
    assert text == ["2023", "2024", "2025", "2026"]
    assert [months[i].month for i in idx] == [1, 1, 1, 1]


def test_kpi_money_is_short_only_from_a_million():
    assert kpi_money(5_377_195, "uah") == f"5,4{NBSP}млн{NBSP}грн"
    assert kpi_money(456_686, "uah") == f"456{NBSP}686{NBSP}грн"
    assert kpi_money(2_100_000, "uah", signed=True) == f"+2,1{NBSP}млн{NBSP}грн"
    assert kpi_money(-220_000, "uah", signed=True) == f"-220{NBSP}000{NBSP}грн"
    assert kpi_money(None, "uah") == "-"


def test_percent_with_decimals_keeps_small_shares():
    assert percent(0.004) == "0%"
    assert percent(0.004, decimals=1) == "0,4%"
