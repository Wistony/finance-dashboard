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
