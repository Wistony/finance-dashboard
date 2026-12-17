"""Measure how fast the dashboard answers: start-up, opening every tab, changing filters and the theme.

Runs the server side of the dashboard without a browser: builds the data, then calls the same callbacks
that Dash calls when a user opens a tab or changes a filter, in the order a user would, and times them.
Works on any data set; by default on the demo data (``python tools/make_demo_data.py --seed 7``).

    python tools/benchmark.py --config demo/config.yaml --out before.json      # measure
    python tools/benchmark.py --compare before.json after.json                 # table "before / after"
    python tools/benchmark.py --config demo/config.yaml --hashes hashes.json   # fingerprints of every output

``--hashes`` writes a hash of every callback output for every step, so two versions of the code can be
checked to show exactly the same numbers and charts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

PAGE_NAMES = {
    "/": "Огляд",
    "/expenses": "Витрати",
    "/dynamics": "Динаміка",
    "/habits": "Звички й ціни",
    "/labels": "Мітки",
    "/savings": "Де зекономити",
}


def _ids(component, found: dict) -> dict:
    """Every component with an id in a layout tree -> {id: component}."""
    if isinstance(component, (list, tuple)):
        for c in component:
            _ids(c, found)
        return found
    cid = getattr(component, "id", None)
    if cid is not None:
        found[cid] = component
    children = getattr(component, "children", None)
    if children is not None and not isinstance(children, str):
        _ids(children, found)
    return found


class Recorder:
    """Keeps the plain Python function of every callback with its inputs and outputs."""

    def __init__(self, app):
        self.callbacks = []
        original = app.callback

        def callback(*args, **kwargs):
            deps = [a for a in args if hasattr(a, "component_id")]
            decorator = original(*args, **kwargs)

            def wrap(func):
                self.callbacks.append(
                    {
                        "func": func,
                        "outputs": [d for d in deps if type(d).__name__ == "Output"],
                        "inputs": [d for d in deps if type(d).__name__ in ("Input", "State")],
                    }
                )
                return decorator(func)

            return wrap

        app.callback = callback


def _serialize(value) -> str:
    from plotly.utils import PlotlyJSONEncoder

    return json.dumps(value, cls=PlotlyJSONEncoder, sort_keys=True, ensure_ascii=False)


def make_dashboard():
    """Build the data and the app the same way ``python -m findash.dashboard`` does; time both."""
    from dash import Dash

    from findash.dashboard import pages
    from findash.pipeline import build

    t0 = time.perf_counter()
    data = build()
    t1 = time.perf_counter()
    recorders = []
    original_init = Dash.__init__

    def init(self, *a, **kw):
        original_init(self, *a, **kw)
        recorders.append(Recorder(self))

    Dash.__init__ = init
    try:
        from findash.dashboard.app import create_app

        app = create_app(data)
    finally:
        Dash.__init__ = original_init
    t2 = time.perf_counter()
    return (
        data,
        app,
        recorders[0],
        pages.PAGES,
        {"Завантаження даних": t1 - t0, "Створення застосунку": t2 - t1},
    )


def store_for(data, recorder, **choice) -> dict:
    """The filters store as the filter bar fills it (``collect_filters``) for the given choice."""
    collect = next(c for c in recorder.callbacks if c["outputs"][0].component_id == "filters")[
        "func"
    ]
    values = {
        "preset": "12m",
        "d_start": None,
        "d_end": None,
        "categories": None,
        "wallets": None,
        "labels": None,
        "currency": "uah",
        "one_offs": "include",
        "theme": None,
        **choice,
    }
    return collect(
        values["preset"],
        values["d_start"],
        values["d_end"],
        values["categories"],
        values["wallets"],
        values["labels"],
        values["currency"],
        values["one_offs"],
        values["theme"],
    )


def run_page(recorder, path: str, page, store: dict, hashes: dict | None, step: str) -> float:
    """Every callback of a page that Dash fires when the page is shown or the filters change."""
    from dash.exceptions import PreventUpdate

    layout_ids = _ids(page.layout(), {})
    state = {
        ("filters", "data"): store
    }  # what a callback sets is what the next one reads (chained callbacks)
    total = 0.0
    for cb in recorder.callbacks:
        outs = [o.component_id for o in cb["outputs"]]
        if not any(o in layout_ids for o in outs) or "filters" not in [
            i.component_id for i in cb["inputs"]
        ]:
            continue
        args = []
        for dep in cb["inputs"]:
            key = (dep.component_id, dep.component_property)
            if key not in state:
                comp = layout_ids.get(dep.component_id)
                state[key] = (
                    getattr(comp, dep.component_property, None) if comp is not None else None
                )
            args.append(state[key])
        t = time.perf_counter()
        try:
            result = cb["func"](*args)
        except PreventUpdate:
            result = "PreventUpdate"
        total += time.perf_counter() - t
        if result != "PreventUpdate":
            values = result if len(cb["outputs"]) > 1 else [result]
            for o, v in zip(cb["outputs"], values):
                state[(o.component_id, o.component_property)] = v
        if hashes is not None:
            text = _serialize(result)
            hashes[f"{step} | {'+'.join(outs)}"] = hashlib.sha256(text.encode()).hexdigest()[:16]
    return total


def scenario(data, recorder, pages_map) -> list[tuple[str, dict, list[str]]]:
    """What a user does, step by step: (step name, filters store, pages whose callbacks fire)."""
    every = list(pages_map)
    base = store_for(data, recorder)
    steps = [(f"Відкрити «{PAGE_NAMES.get(p, p)}»", base, [p]) for p in every]
    steps += [(f"Ще раз «{PAGE_NAMES.get(p, p)}» (ті самі фільтри)", base, [p]) for p in every]
    usd = store_for(data, recorder, currency="usd")
    steps += [
        ("Фільтр: валюта USD на «Огляді»", usd, ["/"]),
        ("Перейти на «Де зекономити» (USD)", usd, ["/savings"]),
    ]
    theme = store_for(data, recorder, currency="usd", theme="dark")
    steps += [("Стиль: темний на «Огляді»", theme, ["/"])]
    for preset in ("3m", "all"):
        s = store_for(data, recorder, preset=preset)
        steps += [
            (f"Період «{preset}» на «Витратах»", s, ["/expenses"]),
            (f"Період «{preset}» на «Динаміці»", s, ["/dynamics"]),
        ]
    s = store_for(data, recorder, one_offs="exclude")
    steps += [
        ("Без разових на «Мітках»", s, ["/labels"]),
        ("Без разових на «Звичках»", s, ["/habits"]),
    ]
    return steps


def measure(repeats: int, hashes_out: str | None) -> dict:
    results: dict[str, list[float]] = {}
    hashes = None
    for i in range(repeats):
        for mod in [m for m in list(sys.modules) if m.startswith("findash")]:
            del sys.modules[mod]  # a fresh start each time: no warm caches from the previous run
        data, app, recorder, pages_map, startup = make_dashboard()
        for name, sec in startup.items():
            results.setdefault(name, []).append(sec)
        hashes = {} if (hashes_out and i == 0) else None
        for name, store, paths in scenario(data, recorder, pages_map):
            sec = sum(run_page(recorder, p, pages_map[p], store, hashes, name) for p in paths)
            results.setdefault(name, []).append(sec)
        if hashes is not None:
            Path(hashes_out).write_text(
                json.dumps(hashes, indent=1, ensure_ascii=False), encoding="utf-8"
            )
    return {name: statistics.median(v) for name, v in results.items()}


def compare(before_file: str, after_file: str) -> None:
    before = json.loads(Path(before_file).read_text(encoding="utf-8"))
    after = json.loads(Path(after_file).read_text(encoding="utf-8"))
    width = max(len(k) for k in before) + 2
    print(f"{'Дія':<{width}}{'До, мс':>9}{'Після, мс':>11}{'Швидше':>9}")
    for k, b in before.items():
        a = after.get(k)
        if a is None:
            continue
        print(f"{k:<{width}}{b * 1000:>9.0f}{a * 1000:>11.0f}{b / a if a else float('inf'):>8.1f}x")
    tb, ta = sum(before.values()), sum(after[k] for k in before if k in after)
    print(f"{'Разом':<{width}}{tb * 1000:>9.0f}{ta * 1000:>11.0f}{tb / ta:>8.1f}x")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--config", help="config.yaml (by default FINDASH_CONFIG or config.yaml)")
    parser.add_argument(
        "--repeats", type=int, default=5, help="how many times to run; the median is shown"
    )
    parser.add_argument("--out", help="save the times (seconds) to this JSON file")
    parser.add_argument("--hashes", help="save a hash of every callback output to this JSON file")
    parser.add_argument(
        "--compare", nargs=2, metavar=("BEFORE", "AFTER"), help="print a table from two --out files"
    )
    args = parser.parse_args()
    if args.compare:
        compare(*args.compare)
        return
    if args.config:
        os.environ["FINDASH_CONFIG"] = args.config
    times = measure(args.repeats, args.hashes)
    for k, v in times.items():
        print(f"{k:<48}{v * 1000:>8.0f} мс")
    if args.out:
        Path(args.out).write_text(json.dumps(times, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
