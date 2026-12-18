import pandas as pd
from conftest import make_settings

from findash.dashboard.filters import PRESET_HINTS, PRESETS, filter_bar, ignored_state
from findash.dashboard.pages import PAGES
from findash.pipeline import build


def _ids(component, found=None):
    found = {} if found is None else found
    cid = getattr(component, "id", None)
    if cid:
        found[cid] = component
    children = getattr(component, "children", None)
    if isinstance(children, (list, tuple)):
        for child in children:
            _ids(child, found)
    elif children is not None and hasattr(children, "to_plotly_json"):
        _ids(children, found)
    return found


def _bar(tmp_path, basic_rates, one_offs=("Item A", "Item B")):
    body = "2024-03-10T12:00:00+00:00,Card,Expense,Food,-5.0,UAH,,,A\n"
    tx = build(make_settings(tmp_path, {"card": body}, basic_rates)).transactions
    return filter_bar(tx, list(one_offs))


def test_filter_bar_has_every_control(tmp_path, basic_rates):
    ids = _ids(_bar(tmp_path, basic_rates))
    for cid in (
        "f-preset",
        "f-dates",
        "f-period-text",
        "f-categories",
        "f-wallets",
        "f-currency",
        "f-one-offs",
        "filters",
    ):
        assert cid in ids, cid


def test_period_presets_are_short_segmented_buttons(tmp_path, basic_rates):
    preset = _ids(_bar(tmp_path, basic_rates))["f-preset"]
    assert [o["value"] for o in preset.options] == list(PRESETS)
    assert all(len(label) <= 12 for label in PRESETS.values())
    assert preset.value == "12m"
    assert "seg" in preset.className


def test_one_off_list_is_visible_next_to_switch(tmp_path, basic_rates):
    bar = _bar(tmp_path, basic_rates)
    switch = _ids(bar)["f-one-offs"]
    assert [o["value"] for o in switch.options] == ["include", "exclude"]
    assert switch.value == "include"
    text = str(bar.to_plotly_json())
    assert "Разові витрати (2)" in text and "Item A, Item B" in text


def test_all_ticked_or_none_means_no_filter():
    from findash.dashboard.filters import selection

    everything = ["A", "B", "C"]
    assert selection(["A", "B", "C"], everything) == []
    assert selection([], everything) == []
    assert selection(None, everything) == []
    assert selection(["B"], everything) == ["B"]


def test_dropdowns_start_with_every_box_ticked(tmp_path, basic_rates):
    from findash.dashboard.filters import select_labels

    ids = _ids(_bar(tmp_path, basic_rates))
    cats = ids["f-categories"]
    assert cats.value == cats.options and "select-all" in cats.className
    assert select_labels(["A", "B"], ["A", "B"], "Усі", "Кат")["selected_count"] == "Усі"
    assert select_labels(["A"], ["A", "B"], "Усі", "Кат")["selected_count"] == "Кат: {num_selected}"


def test_filters_read_last_date_from_store():
    from findash.dashboard.filters import Filters

    store = {
        "start": "2024-01-01",
        "end": "2024-12-31",
        "currency": "usd",
        "last_date": "2024-12-14",
    }
    assert Filters.from_store(store).last_date == pd.Timestamp("2024-12-14")
    assert Filters.from_store({**store, "last_date": None}).last_date is None


def test_untick_all_keeps_boxes_empty():
    """ "Зняти всі" must not snap back to every box ticked: the state only sets labels and class."""
    from findash.dashboard.filters import select_state

    everything = ["A", "B", "C"]
    labels, cls = select_state([], everything, "Усі", "Кат")
    assert cls == "select-none" and labels["selected_count"] == "Усі"
    assert select_state(None, everything, "Усі", "Кат")[1] == "select-none"
    assert select_state(["A", "B", "C"], everything, "Усі", "Кат")[1] == "select-all"
    labels, cls = select_state(["A"], everything, "Усі", "Кат")
    assert cls == "" and labels["selected_count"] == "Кат: {num_selected}"


def test_every_preset_explains_itself_on_hover(tmp_path, basic_rates):
    preset = _ids(_bar(tmp_path, basic_rates))["f-preset"]
    assert set(PRESET_HINTS) == set(PRESETS)
    assert [o["label"].title for o in preset.options] == [PRESET_HINTS[k] for k in PRESETS]


def test_filter_wrappers_have_ids_for_dimming(tmp_path, basic_rates):
    ids = _ids(_bar(tmp_path, basic_rates))
    for cid in ("fw-categories", "fw-wallets", "fw-labels", "fw-one-offs", "f-off-note"):
        assert cid in ids, cid


def test_ignored_filters_are_dimmed_and_named():
    classes, titles, note, note_class = ignored_state({"wallets", "one_offs"})
    assert classes == [
        "filter-select",
        "filter-select filter-off",
        "filter-select",
        "filter-oneoff filter-off",
    ]
    assert titles[0] is None and titles[1] and titles[3]
    assert note == "На цій сторінці не діють: гаманці, разові витрати"
    assert note_class == "filter-off-note"


def test_page_without_ignored_filters_hides_the_note():
    classes, titles, note, note_class = ignored_state(())
    assert "filter-off" not in " ".join(classes) and not any(titles)
    assert note == "" and "d-none" in note_class


def test_pages_declare_only_known_filters():
    known = {"categories", "wallets", "labels", "one_offs"}
    for page in PAGES.values():
        assert set(getattr(page, "IGNORED_FILTERS", ())) <= known
    assert known == PAGES["/silpo"].IGNORED_FILTERS
    assert {"one_offs"} == PAGES["/savings"].IGNORED_FILTERS
