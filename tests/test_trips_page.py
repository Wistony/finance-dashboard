"""Trips and events page and the e-mail details in the Expenses drill-down, on invented demo data."""

import json
import subprocess
import sys

import pandas as pd
import plotly
import pytest

from findash import gmail as G
from findash.config import REPO_ROOT, load_settings
from findash.dashboard.filters import Filters
from findash.dashboard.pages import expenses
from findash.dashboard.pages import trips as page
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


def _filters(start="2024-07-01", end="2026-06-30", currency="uah"):
    return Filters(pd.Timestamp(start), pd.Timestamp(end), (), (), currency, False)


def test_demo_letters_are_linked(demo):
    g = demo.gmail
    assert not g.trains.empty and not g.events.empty and not g.stays.empty
    buys = g.trains[~g.trains["refund"]]
    assert buys["tx_id"].notna().all()  # every demo ticket was paid by the demo card
    assert g.events["tx_id"].notna().all()
    assert g.receipts["tx_id"].notna().all()  # card and cash receipts
    assert g.stays["cancelled"].any()


def test_page_shows_every_block(demo):
    answer = page.page(demo.gmail, _filters())
    assert len(answer) == len(page.OUTPUTS)
    text = _text(answer)
    for words in ("Поїздки потягом", "Витрачено на квитки", "Ночей у готелях", "Напрямок потяга"):
        assert words in text
    for words in ("За ніч", "Житло", "Подія", "Квитків"):
        assert words in text
    assert "Немає" not in _text(answer[2])  # rides chart has data


def test_page_in_dollars_and_empty_period(demo):
    assert "$" in _text(page.page(demo.gmail, _filters(currency="usd"))[1])
    empty = page.page(demo.gmail, _filters("2020-01-01", "2020-12-31"))
    assert "Немає поїздок" in _text(empty)
    assert "Немає бронювань" in _text(empty)
    assert "Немає квитків на події" in _text(empty)


def test_page_without_letters():
    answer = page.page(G.Gmail(), _filters())
    assert "Напиши Claude" in answer[0]
    assert len(answer) == len(page.OUTPUTS)


def test_drill_table_shows_receipt_and_event(demo):
    letters = G.details_by_transaction(demo.gmail)
    events = {k for k, v in letters.items() if "event" in v}
    receipts = {k for k, v in letters.items() if "receipt" in v}
    assert events and receipts
    rows = demo.transactions[demo.transactions["id"].isin(events | receipts)]
    text = _text(expenses.transactions_table(rows, "uah", letters=letters))
    assert "квитки:" in text and "чек з пошти" in text
    title = letters[next(iter(events))]["event"].title
    assert title in text
    assert "чек з пошти" not in _text(expenses.transactions_table(rows, "uah"))
