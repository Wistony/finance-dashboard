"""Expenses page on synthetic data: figures, KPI tiles, drill-down table."""

import pandas as pd
from conftest import make_settings

from findash.dashboard.filters import Filters
from findash.dashboard.pages import expenses
from findash.dashboard.theme import T
from findash.metrics import by_category, category_change, category_month
from findash.pipeline import build

BODY = (
    "2024-02-10T12:00:00+00:00,Card,Expense,Food,-50.0,UAH,,,A\n"
    "2024-03-10T12:00:00+00:00,Card,Expense,Food,-80.0,UAH,lunch,,A\n"
    "2024-03-11T12:00:00+00:00,Card,Expense,Taxi,-40.0,UAH,,,A\n"
    "2024-03-11T13:00:00+00:00,Card,Income,Salary,1000.0,UAH,,,A\n"
)
RATES = [
    (f"{d:%d.%m.%Y}", c, r)
    for d in pd.date_range("2024-02-01", "2024-03-31")
    for c, r in (("USD", 40.0), ("EUR", 44.0))
]


def _data(tmp_path):
    return build(make_settings(tmp_path, {"card": BODY}, RATES))


def _filters(currency="uah"):
    return Filters.from_store(
        {
            "start": "2024-03-01",
            "end": "2024-03-31",
            "categories": [],
            "wallets": [],
            "currency": currency,
            "exclude_one_offs": False,
        }
    )


def test_category_bars_largest_on_top_and_clickable(tmp_path):
    rows = _filters().rows(_data(tmp_path).transactions)
    fig = expenses.category_bars(by_category(rows, "uah"), "uah", selected="Taxi")
    bar = fig.data[0]
    assert list(bar.y) == ["Taxi", "Food"]  # plotly draws bottom-up, so Food is on top
    assert list(bar.customdata) == ["Taxi", "Food"]
    assert bar.marker.color[0] == T.expense and bar.marker.color[1] == T.muted


def test_change_bars_color_by_direction(tmp_path):
    tx = _data(tmp_path).transactions
    f = _filters()
    change = category_change(f.rows(tx), f.previous_rows(tx), "uah")
    bar = expenses.change_bars(change, "uah").data[0]
    colors = dict(zip(bar.y, bar.marker.color))
    assert colors == {"Food": T.more, "Taxi": T.more}


def test_heatmap_marks_partial_month(tmp_path):
    rows = _filters().rows(_data(tmp_path).transactions)
    fig = expenses.heatmap(
        category_month(rows, "uah"), "uah", partial_month=pd.Timestamp("2024-03-01")
    )
    assert list(fig.data[0].x) == ["бер 2024*"]
    assert fig.data[0].customdata[0][0].startswith("2024-03-01")


def test_empty_selection_gives_message_not_error():
    empty = pd.DataFrame(columns=["category", "amount", "transactions", "share"])
    fig = expenses.category_bars(empty, "uah")
    assert fig.layout.annotations[0].text.startswith("Немає витрат")


def test_kpis_use_selected_currency(tmp_path):
    tx = _data(tmp_path).transactions
    f = _filters("usd")
    tiles = str(expenses.kpi_tiles(f.rows(tx), f.previous_rows(tx), f, pd.Timestamp("2024-03-15")))
    assert "$3" in tiles  # 120 UAH / 40 = $3
    assert "немає повних місяців" in tiles  # data ends mid-month, March is not whole
    assert "Food" in tiles


def test_average_per_month_counts_whole_months_only(tmp_path):
    tx = _data(tmp_path).transactions
    f = Filters.from_store({"start": "2024-02-01", "end": "2024-03-31", "currency": "uah"})
    tiles = str(expenses.kpi_tiles(f.rows(tx), None, f, pd.Timestamp("2024-03-15")))
    assert "за 1 повн. міс. (неповні місяці не враховано)" in tiles
    assert "'50" in tiles.replace("\u00a0", "")  # only February: 50 UAH, not (50 + 120) / 2


def test_months_in_period_stops_at_last_date():
    f = Filters.from_store({"start": "2024-01-01", "end": "2024-12-31", "currency": "uah"})
    assert expenses.months_in_period(f, pd.Timestamp("2024-03-15")) == 3
    assert expenses.months_in_period(f, None) == 12


def test_transactions_table_sorts_and_shows_original_currency(tmp_path):
    rows = _filters().rows(_data(tmp_path).transactions)
    rows = rows[rows["kind"] == "expense"]
    table = str(expenses.transactions_table(rows, "usd", sort="amount"))
    assert table.index("$2") < table.index("$1")  # 80 UAH before 40 UAH
    assert "грн" in table  # original amount in UAH next to USD


def test_layout_ids_have_page_prefix():
    ids = []

    def walk(node):
        if getattr(node, "id", None):
            ids.append(node.id)
        children = getattr(node, "children", None)
        for child in children if isinstance(children, list) else [children]:
            if child is not None and hasattr(child, "to_plotly_json"):
                walk(child)

    walk(expenses.layout())
    assert ids and all(i.startswith("expenses-") for i in ids)


def test_top_expenses_largest_first_and_only_expenses(tmp_path):
    rows = _filters().rows(_data(tmp_path).transactions)
    top = expenses.top_expenses(rows, "uah", n=1)
    assert top["amount_abs"].tolist() == [80.0]
    assert set(expenses.top_expenses(rows, "uah")["kind"]) == {"expense"}  # income never in the top


def test_top_expenses_bars_keep_equal_labels_apart(tmp_path):
    body = (
        "2024-03-10T12:00:00+00:00,Card,Expense,Food,-20.0,UAH,,,A\n"
        "2024-03-10T13:00:00+00:00,Card,Expense,Food,-20.0,UAH,,,A\n"
    )
    rows = _filters().rows(build(make_settings(tmp_path, {"card": body}, RATES)).transactions)
    fig = expenses.top_expenses_bars(expenses.top_expenses(rows, "uah"), "uah")
    assert len(fig.data[0].y) == 2 and len(set(fig.data[0].y)) == 2
    assert list(fig.layout.yaxis.ticktext) == ["10.03.2024 · Food"] * 2


def test_top_expenses_empty():
    fig = expenses.top_expenses_bars(
        expenses.top_expenses(pd.DataFrame(columns=["kind", "amount_uah", "date"]), "uah"), "uah"
    )
    assert fig.layout.annotations[0].text.startswith("Немає витрат")


def test_full_months_skip_cut_and_unfinished_months():
    f = Filters.from_store({"start": "2024-01-15", "end": "2024-12-31", "currency": "uah"})
    months = expenses.full_months(f, pd.Timestamp("2024-04-10"))
    assert months == [pd.Timestamp("2024-02-01"), pd.Timestamp("2024-03-01")]


def test_category_average_counts_empty_months_as_zero():
    matrix = pd.DataFrame(
        {pd.Timestamp("2024-02-01"): [30.0], pd.Timestamp("2024-03-01"): [0.0]}, index=["Food"]
    )
    months = [pd.Timestamp("2024-01-01"), pd.Timestamp("2024-02-01"), pd.Timestamp("2024-03-01")]
    assert expenses.category_average(matrix, months)["Food"] == 10.0


def test_heatmap_average_column_is_separate_and_neutral(tmp_path):
    rows = _filters().rows(_data(tmp_path).transactions)
    matrix = category_month(rows, "uah")
    fig = expenses.heatmap(
        matrix, "uah", average=expenses.category_average(matrix, list(matrix.columns))
    )
    assert len(fig.data) == 2
    avg = fig.data[1]
    assert list(avg.x) == ["Середнє"] and avg.xaxis == "x2"
    assert avg.colorscale[0][1] == avg.colorscale[-1][1]  # one flat fill, not the heat-map scale
    assert [t[0] for t in avg.text] == ["80", "40"]


def test_unfinished_period_is_compared_up_to_the_same_day(tmp_path):
    tx = _data(tmp_path).transactions
    f = Filters.from_store(
        {"start": "2024-03-01", "end": "2024-03-31", "currency": "uah", "last_date": "2024-03-15"}
    )
    assert f.previous_period() == (pd.Timestamp("2024-02-01"), pd.Timestamp("2024-02-15"))
    assert expenses.comparison_text(f) == "01.03.2024 - 15.03.2024 з 01.02.2024 - 15.02.2024"
    early = Filters.from_store({"start": "2020-01-01", "end": "2020-01-31", "currency": "uah"})
    assert early.previous_rows(tx) is None


def test_average_counts_only_months_with_data():
    f = Filters.from_store(
        {
            "start": "2024-01-01",
            "end": "2024-12-31",
            "currency": "uah",
            "first_date": "2024-09-01",
            "last_date": "2024-12-14",
        }
    )
    assert expenses.months_in_period(f, f.last_date) == 4
    assert expenses.full_months(f, f.last_date) == list(
        pd.date_range("2024-09-01", "2024-11-01", freq="MS")
    )


def test_change_bars_leave_room_for_labels():
    change = pd.DataFrame(
        {
            "category": ["A", "B"],
            "current": [0.0, 80.0],
            "previous": [100.0, 0.0],
            "change": [-100.0, 80.0],
        }
    )
    lo, hi = expenses.change_bars(change, "uah").layout.xaxis.range
    room = 100 * expenses.LABEL_ROOM
    assert lo == -100 - room and hi == 80 + room


def test_change_bars_one_side_only_keeps_axis_tight():
    change = pd.DataFrame(
        {"category": ["A"], "current": [0.0], "previous": [50.0], "change": [-50.0]}
    )
    lo, hi = expenses.change_bars(change, "uah").layout.xaxis.range
    assert lo < -50 and 0 < hi <= 5
