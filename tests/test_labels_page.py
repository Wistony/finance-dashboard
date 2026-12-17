"""Labels page on synthetic data (example reference files from config/examples)."""

import json

import pandas as pd
import plotly
from conftest import make_settings

from findash.dashboard.filters import Filters
from findash.dashboard.pages import labels as page
from findash.label_metrics import (
    classify_gaps,
    coverage,
    coverage_by,
    group_categories,
    groups,
    subscription_gaps,
    subscription_matrix,
    subscriptions_by_year,
)
from findash.pipeline import build

BODY = (
    "2024-07-01T09:00:00+00:00,Card,Expense,Travel,-300.0,UAH,,Sea trip,A\n"
    "2024-07-02T09:00:00+00:00,Card,Expense,Food,-100.0,UAH,,Sea trip,A\n"
    '2024-09-20T09:00:00+00:00,Card,Expense,Fun,-80.0,UAH,,"Conference,Conference city",A\n'
    "2024-07-05T09:00:00+00:00,Card,Expense,Fun,-40.0,UAH,,Music,A\n"
    "2024-09-05T09:00:00+00:00,Card,Expense,Fun,-40.0,UAH,,Music,A\n"
    "2024-08-15T09:00:00+00:00,Card,Expense,Food,-60.0,UAH,,,A\n"
)
RATES = [
    (f"{d:%d.%m.%Y}", c, r)
    for d in pd.date_range("2024-06-01", "2024-10-31")
    for c, r in (("USD", 40.0), ("EUR", 44.0))
]


def _text(component) -> str:
    """Everything a Dash component renders, as one string (str() of a component is shortened)."""
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder, ensure_ascii=False).replace(
        "\u00a0", " "
    )


def _data(tmp_path):
    return build(make_settings(tmp_path, {"card": BODY}, RATES))


def _filters(start="2024-07-01", end="2024-09-30", currency="uah"):
    return Filters.from_store(
        {
            "start": start,
            "end": end,
            "categories": [],
            "wallets": [],
            "currency": currency,
            "exclude_one_offs": False,
        }
    )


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
    assert ids and all(i.startswith("labels-") for i in ids)


def test_coverage_tile_tells_share(tmp_path):
    d = _data(tmp_path)
    f = _filters()
    rows = f.rows(d.transactions)
    cov = coverage(rows, d.labels, "uah")
    assert (cov.expenses, cov.labeled) == (6, 5)
    tiles = _text(
        page.kpi_tiles(
            cov,
            groups(rows, d.labels, d.label_dictionary, "uah", "trip"),
            subscription_matrix(rows, d.labels, d.label_dictionary, "uah"),
            "uah",
            f.full_months(),
        )
    )
    assert "90%" in tiles  # 560 of 620 UAH
    assert "400" in tiles  # the trip


def test_trips_table_in_usd_marks_cut_off_trip(tmp_path):
    d = _data(tmp_path)
    f = _filters(start="2024-07-02", currency="usd")
    rows = f.rows(d.transactions)
    table = groups(rows, d.labels, d.label_dictionary, "usd", "trip")
    comp = group_categories(rows, d.labels, d.label_dictionary, "usd", "trip")
    html = _text(page.groups_table(table, comp, "usd", {"Море, липень 2024": 10.0}))
    assert "$2" in html and "частково" in html and "Food 100%" in html


def test_event_with_two_labels_is_one_row(tmp_path):
    d = _data(tmp_path)
    events = groups(_filters().rows(d.transactions), d.labels, d.label_dictionary, "uah", "event")
    assert events["name"].tolist() == ["Конференція 2024"] and events["amount"].tolist() == [80.0]


def test_empty_groups_message():
    empty = pd.DataFrame(columns=["name", "amount"])
    assert "Немає подій" in _text(page.groups_table(empty, empty, "uah", kind="подій"))


def _gaps(d, f):
    rows = f.rows(d.transactions)
    months = page.period_months(f, pd.Timestamp("2024-09-30"))
    matrix = subscription_matrix(rows, d.labels, d.label_dictionary, "uah", months)
    return matrix, classify_gaps(subscription_gaps(matrix), rows, d.labels, d.label_dictionary)


def test_subscription_gap_without_similar_payment_is_pause(tmp_path):
    matrix, gaps = _gaps(_data(tmp_path), _filters())
    fig = page.subscriptions_heatmap(matrix, gaps, "uah")
    assert fig.data[0].text[0] == ["40", page.PAUSE_MARK, "40"]
    note = page.gaps_note(gaps)
    assert "пауза" in note and "схоже, тег пропущено" not in note
    assert "серп 2024" not in note  # the note explains the mark only, months are in the matrix
    assert page.gaps_note(gaps, short=True).startswith("«п» - пауза")


def test_subscription_gap_with_unlabeled_similar_payment(tmp_path):
    body = BODY + "2024-08-05T09:00:00+00:00,Card,Expense,Fun,-41.0,UAH,,,A\n"
    d = build(make_settings(tmp_path, {"card": body}, RATES))
    matrix, gaps = _gaps(d, _filters())
    fig = page.subscriptions_heatmap(matrix, gaps, "uah")
    assert fig.data[0].text[0] == ["40", page.GAP_MARK, "40"]
    assert "05.08" in fig.data[0].hovertext[0][1] and "41" in fig.data[0].hovertext[0][1]
    assert "05.08" not in page.gaps_note(gaps) and "тег пропущено" in page.gaps_note(gaps)


def test_heat_scale_keeps_cheap_services_visible():
    color, zmin, zmax = page.heat_scale(
        [[25.0, 0.0, 30.0], [200.0, 6000.0, 210.0]] + [[100.0] * 3] * 10
    )
    assert color[0][1] is None  # no payment stays empty
    assert zmin < color[0][0] < zmax  # the cheapest still gets a tint above the bottom
    assert color[1][1] > zmax  # a rare peak is capped (just the darkest)
    assert page.heat_scale([[0.0, 0.0]])[0] == [[None, None]]


def test_yearly_table_and_coverage_figures(tmp_path):
    d = _data(tmp_path)
    rows = _filters().rows(d.transactions)
    assert "80 грн" in _text(
        page.yearly_table(subscriptions_by_year(rows, d.labels, d.label_dictionary, "uah"), "uah")
    )
    fig = page.coverage_categories_figure(coverage_by(rows, d.labels, "uah", "category"), "uah")
    assert [t.name for t in fig.data] == ["з тегом", "без тегу"]
    months = page.coverage_months_figure(coverage_by(rows, d.labels, "uah", "month"), "uah")
    assert len(months.data[0].x) == 3


def test_long_coverage_axis_is_not_crowded():
    months = pd.date_range("2022-12-01", periods=49, freq="MS")
    by_month = pd.DataFrame(
        {
            "month": months,
            "share": 0.4,
            "amount": 100.0,
            "labeled": 40.0,
            "labeled_transactions": 2,
            "transactions": 5,
        }
    )
    axis = page.coverage_months_figure(by_month, "uah").layout.xaxis
    assert axis.tickangle == 0 and list(axis.ticktext) == ["2023", "2024", "2025", "2026"]


def test_empty_period_gives_messages(tmp_path):
    d = _data(tmp_path)
    rows = _filters("2024-10-01", "2024-10-31").rows(d.transactions)
    assert page.coverage_months_figure(
        coverage_by(rows, d.labels, "uah", "month"), "uah"
    ).layout.annotations
    assert page.subscriptions_heatmap(pd.DataFrame(), pd.DataFrame(), "uah").layout.annotations
