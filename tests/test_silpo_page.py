"""Silpo page and the receipt contents in the Expenses drill-down, on invented demo data."""

import json
import subprocess
import sys

import pandas as pd
import plotly
import pytest

from findash import silpo as S
from findash.config import REPO_ROOT, load_settings
from findash.dashboard.filters import Filters
from findash.dashboard.pages import expenses
from findash.dashboard.pages import silpo as page
from findash.pipeline import build


def _text(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder, ensure_ascii=False)


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    out = tmp_path_factory.mktemp("demo")
    subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / "make_demo_data.py"), "--out", str(out)]
        + ["--seed", "11", "--years", "2", "--end", "2026-06-30"],
        check=True,
        capture_output=True,
    )
    return build(load_settings(out / "config.yaml"))


def _filters(start="2025-01-01", end="2026-06-30", currency="uah"):
    return Filters(pd.Timestamp(start), pd.Timestamp(end), (), (), currency, False)


def test_page_shows_every_block(demo):
    answer = page.page(demo.silpo, _filters())
    assert len(answer) == len(page.OUTPUTS)
    text = _text(answer)
    for words in ("Витрачено в Сільпо", "від цін без знижок", "у гривнях", "з чеком", "Чеків"):
        assert words in text
    assert "Немає" not in _text(answer[2])  # category bars have data


def test_page_in_dollars_and_empty_period(demo):
    assert "$" in _text(page.page(demo.silpo, _filters(currency="usd"))[1])
    empty = page.page(demo.silpo, _filters("2020-01-01", "2020-12-31"))
    assert "Немає чеків за вибраний період" in _text(empty)


def test_page_without_receipts():
    answer = page.page(S.Silpo(), _filters())
    assert "Напиши Claude" in answer[0]
    assert len(answer) == len(page.OUTPUTS)


def test_small_helpers():
    assert "щонайменше" in _text(page.index_figure(pd.DataFrame()))
    assert "щонайменше у 3" in _text(page.price_table(pd.DataFrame()))
    assert "Немає товарів" in _text(page.products_table(pd.DataFrame(), "uah"))
    assert "Немає товарів" in _text(page.frequent_table(pd.DataFrame()))
    assert page.coverage_caption(pd.DataFrame()) == ""
    assert "Немає" in _text(page.coverage_figure(pd.DataFrame()))
    assert "Немає" in _text(page.discount_figure(pd.DataFrame(), "uah"))
    assert "Немає" in _text(page.category_bars(pd.DataFrame(), "uah"))
    assert "Немає" in _text(page.category_heatmap(pd.DataFrame(), "uah"))


def test_drill_table_unfolds_receipt(demo):
    receipts = S.items_by_transaction(demo.silpo)
    tx_id = next(iter(receipts))
    rows = demo.transactions[demo.transactions["id"] == tx_id]
    text = _text(expenses.transactions_table(rows, "uah", receipts=receipts))
    assert "чек Сільпо" in text
    assert receipts[tx_id]["name"].iloc[0] in text
    assert "чек Сільпо" not in _text(expenses.transactions_table(rows, "uah"))
