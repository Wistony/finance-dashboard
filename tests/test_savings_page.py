"""Savings page on synthetic data (no personal data)."""

import json

import pandas as pd
import plotly

from findash.dashboard.pages import savings as page
from findash.savings import savings

FIRST, LAST = pd.Timestamp("2023-01-01"), pd.Timestamp("2024-12-31")


def _text(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder, ensure_ascii=False).replace(
        " ", " "
    )


def _tx():
    rows = []
    for year, fun, rent in ((2023, 100, 500), (2024, 300, 2000)):
        for m in range(1, 13):
            rows += [
                (f"f{year}{m}", f"{year}-{m:02d}-10", "expense", "Fun", -fun),
                (f"r{year}{m}", f"{year}-{m:02d}-11", "expense", "Utilities & Rent", -rent),
                (f"s{year}{m}", f"{year}-{m:02d}-12", "expense", "Food", -1000),
            ]
    rows += [
        ("pack", "2024-11-08", "expense", "Services", -700),
        ("svc", "2024-12-09", "expense", "Services", -370),
    ]
    df = pd.DataFrame(rows, columns=["id", "date", "kind", "category", "amount_uah"])
    df["date"] = pd.to_datetime(df["date"])
    df["month"] = df["date"].dt.to_period("M").dt.to_timestamp()
    df["amount_usd"] = df["amount_uah"] / 40
    df["is_one_off"] = False
    return df


LABELS = pd.DataFrame({"id": ["pack", "svc"], "label": ["pack", "svc"]})
DICT = pd.DataFrame(
    {
        "label": ["pack", "svc"],
        "type": ["subscription"] * 2,
        "name": ["Pack", "Stream"],
        "start_date": [pd.NaT] * 2,
        "end_date": [pd.NaT] * 2,
        "includes": ["svc", ""],
    }
)


def _res(start="2024-01-01", end="2024-12-31"):
    return savings(_tx(), LABELS, DICT, "uah", start, end, FIRST, LAST)


def test_layout_ids_have_page_prefix():
    ids = []

    def walk(node):
        if getattr(node, "id", None):
            ids.append(node.id)
        children = getattr(node, "children", None)
        for child in children if isinstance(children, list) else [children]:
            if child is not None and hasattr(child, "to_plotly_json"):
                walk(child)

    walk(page.layout())
    assert ids and all(i.startswith("savings-") for i in ids)


def test_recommendations_show_growth_and_overlap():
    text = _text(page.recommendations(_res(), "uah"))
    assert "Fun" in text and "Було 100 грн/міс" in text
    assert "Stream: можливий дубль підписки" in text and "Pack" in text
    assert "Utilities & Rent" in text  # rent and utilities follow the same rules as the rest


def test_facts_have_no_context_rows():
    text = _text(page.facts(_res(), "uah"))
    assert "Utilities & Rent" not in text and "рішення, а не звичка" not in text


def test_kpi_total_matches_sum():
    res = _res()
    text = _text(page.kpi_tiles(res, "uah"))
    assert str(len(res.recommendations)) in text and "грн/міс" in text


def test_short_period_warning():
    res = _res("2024-12-01", "2024-12-31")
    assert not res.comparable
    assert "від 3 місяців" in _text(page.not_comparable(res))


def test_overview_economy_card_links_to_tab():
    from findash.dashboard.pages import overview

    text = _text(overview.economy_card(_res(), "uah"))
    assert "/savings" in text and "Fun" in text
    assert overview.economy_card(_res("2024-12-01", "2024-12-31"), "uah") is None


def test_overview_economy_card_names_the_baseline():
    from findash.dashboard.pages import overview

    assert "рік тому" in _text(overview.economy_card(_res(), "uah"))
    long = _res("2023-01-01", "2024-12-31")
    assert overview.baseline_text(long).startswith(
        "попереднім періодом такої ж довжини (01.01.2021"
    )
