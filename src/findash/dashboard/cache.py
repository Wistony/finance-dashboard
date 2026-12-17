"""Results kept in memory while the dashboard runs, so the same work is not done twice.

The data is loaded once at start-up and does not change until the dashboard restarts. So a result depends
only on its arguments: another filter choice is another key, and a restart starts with empty caches.

- ``memo``: a whole callback answer for the same inputs (opening a tab again, going back to a filter choice).
- ``rows``: the filtered transactions, shared by every callback and page that asks for the same selection.
- ``savings``: the "Де зекономити" calculation, shared by the Overview card and the "Де зекономити" tab.
"""

from __future__ import annotations

import functools
import json
import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable

import pandas as pd

from ..metrics import filter_tx
from ..savings import Savings
from ..savings import savings as compute_savings

MAX_ENTRIES = 16
_all: list[LRU] = []


class LRU:
    """A small "least recently used" store; safe when Dash answers several requests at once."""

    def __init__(self, maxsize: int = MAX_ENTRIES):
        self.maxsize = maxsize
        self._items: OrderedDict = OrderedDict()
        self._lock = threading.Lock()
        self.hits = self.misses = 0
        _all.append(self)

    def get(self, key: Hashable, compute: Callable):
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                self.hits += 1
                return self._items[key]
        value = compute()  # outside the lock: other requests keep going meanwhile
        with self._lock:
            self.misses += 1
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self.maxsize:
                self._items.popitem(last=False)
        return value

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self.hits = self.misses = 0

    def __len__(self) -> int:
        return len(self._items)


def clear_all() -> None:
    """Forget everything (tests and the benchmark start from empty caches)."""
    for cache in _all:
        cache.clear()


def _key(args: tuple) -> str:
    return json.dumps(args, sort_keys=True, default=str, ensure_ascii=False)


def memo(callback):
    """Remember a callback's answer for the same input values.

    Only for callbacks whose answer depends on nothing but their inputs (not on ``ctx.triggered_id``).
    ``PreventUpdate`` is raised again every time and never stored.
    """
    cache = LRU()

    @functools.wraps(callback)
    def wrapper(*args):
        return cache.get(_key(args), lambda: callback(*args))

    wrapper.cache = cache
    return wrapper


_rows = LRU(64)


def _tuple(values) -> tuple:
    return tuple(values) if values else ()


def rows(
    tx: pd.DataFrame,
    start=None,
    end=None,
    categories=None,
    wallets=None,
    exclude_one_offs: bool = False,
    labels=None,
) -> pd.DataFrame:
    """``metrics.filter_tx`` remembered for the dashboard's transactions.

    The stored entry keeps ``tx`` itself, so its ``id`` cannot be taken by another table while the entry lives.
    A shallow copy goes out: adding a column to it never changes the stored table.
    """
    key = (
        id(tx),
        None if start is None else pd.Timestamp(start),
        None if end is None else pd.Timestamp(end),
        _tuple(categories),
        _tuple(wallets),
        bool(exclude_one_offs),
        _tuple(labels),
    )
    _, out = _rows.get(
        key, lambda: (tx, filter_tx(tx, start, end, categories, wallets, exclude_one_offs, labels))
    )
    return out.copy(deep=False)


_savings = LRU()


def savings(
    data, categories, wallets, currency: str, start, end, last_date, labels=None
) -> Savings:
    """The "Де зекономити" result (one-offs never count there); the same for the Overview card and the tab."""
    tx = data.transactions
    last_date = last_date if last_date is not None else tx["date"].max()
    key = (
        id(data),
        _tuple(categories),
        _tuple(wallets),
        currency,
        pd.Timestamp(start),
        pd.Timestamp(end),
        pd.Timestamp(last_date),
        _tuple(labels),
    )

    def compute():
        picked = rows(tx, None, None, categories, wallets, exclude_one_offs=True, labels=labels)
        return data, compute_savings(
            picked,
            data.labels,
            data.label_dictionary,
            currency,
            start,
            end,
            tx["date"].min(),
            last_date,
        )

    return _savings.get(key, compute)[1]
