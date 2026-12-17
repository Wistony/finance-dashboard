"""Caches of the running dashboard: same answers as without them, never stale, never shared by mistake."""

import importlib.util
import subprocess
import sys

import pandas as pd
import pytest
from dash.exceptions import PreventUpdate

from findash.config import REPO_ROOT
from findash.dashboard import cache
from findash.metrics import filter_tx


def _tx():
    df = pd.DataFrame(
        {
            "id": ["a", "b", "c", "d"],
            "date": pd.to_datetime(["2024-01-05", "2024-02-05", "2024-02-06", "2024-03-01"]),
            "kind": ["expense", "expense", "income", "transfer"],
            "category": ["Food", "Taxi", "Salary", None],
            "wallet": ["Card", "Cash", "Card", "Card"],
            "is_one_off": [False, True, False, False],
            "amount_uah": [-10.0, -20.0, 100.0, -5.0],
        }
    )
    return df


def test_rows_same_as_filter_tx_and_a_copy():
    cache.clear_all()
    tx = _tx()
    for args in [
        (None, None, None, None, False),
        ("2024-02-01", "2024-02-29", None, None, False),
        (None, None, ["Food"], ["Card"], False),
        (None, None, None, None, True),
    ]:
        expected = filter_tx(tx, *args)
        pd.testing.assert_frame_equal(cache.rows(tx, *args), expected)
        pd.testing.assert_frame_equal(cache.rows(tx, *args), expected)  # from the cache
    got = cache.rows(tx)
    got["extra"] = 1  # a caller adding a column must not change what the next caller gets
    assert "extra" not in cache.rows(tx).columns


def test_rows_of_another_table_are_not_mixed_up():
    cache.clear_all()
    one, two = _tx(), _tx().assign(amount_uah=lambda d: d["amount_uah"] * 2)
    assert cache.rows(one)["amount_uah"].sum() * 2 == cache.rows(two)["amount_uah"].sum()


def test_memo_keeps_answers_per_input_and_never_stores_prevent_update():
    calls = []

    @cache.memo
    def callback(store, sort):
        calls.append((store, sort))
        if store is None:
            raise PreventUpdate
        return {"n": len(calls)}

    store = {"start": "2024-01-01", "categories": ["Food"]}
    assert callback(store, "date") == callback(dict(store), "date")
    assert len(calls) == 1
    callback(store, "amount")
    callback({**store, "categories": ["Taxi"]}, "date")
    assert len(calls) == 3
    for _ in range(2):
        with pytest.raises(PreventUpdate):
            callback(None, "date")
    assert len(calls) == 5


def test_lru_forgets_the_oldest():
    lru = cache.LRU(maxsize=2)
    for k in "abc":
        lru.get(k, lambda k=k: k)
    assert len(lru) == 2
    assert lru.get("a", lambda: "again") == "again"


def _benchmark():
    spec = importlib.util.spec_from_file_location("benchmark", REPO_ROOT / "tools" / "benchmark.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_page_answers_the_same_from_the_cache(tmp_path, monkeypatch):
    """On demo data: a tab opened again (from the cache) shows exactly what it showed the first time,
    and a run with empty caches gives the same as a run with filled ones."""
    out = tmp_path / "demo"
    subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "make_demo_data.py"),
            "--out",
            str(out),
            "--seed",
            "5",
            "--years",
            "2",
            "--end",
            "2026-06-30",
        ],
        check=True,
        capture_output=True,
    )
    monkeypatch.setenv("FINDASH_CONFIG", str(out / "config.yaml"))
    bench = _benchmark()
    data, _app, recorder, pages, _ = bench.make_dashboard()
    runs = []
    for _ in range(2):
        hashes = {}
        for name, store, paths in bench.scenario(data, recorder, pages):
            for p in paths:
                bench.run_page(recorder, p, pages[p], store, hashes, name)
        runs.append(hashes)
        cache.clear_all()
    assert runs[0] == runs[1]
    first = {k.split(" | ")[1]: v for k, v in runs[0].items() if k.startswith("Відкрити")}
    again = {k.split(" | ")[1]: v for k, v in runs[0].items() if k.startswith("Ще раз")}
    assert first and first == again
