"""Global filters shared by every page: period, categories, wallets, currency, one-offs."""

from __future__ import annotations

from dataclasses import dataclass

import dash_bootstrap_components as dbc
import pandas as pd
from dash import dcc, html

from ..metrics import comparable_period, data_covers, full_months
from . import cache

PRESETS = {
    "month": "Місяць",
    "3m": "3 міс",
    "6m": "6 міс",
    "12m": "12 міс",
    "ytd": "Цей рік",
    "last_year": "Минулий рік",
    "all": "Усе",
    "custom": "Свій період",
}


@dataclass(frozen=True)
class Filters:
    start: pd.Timestamp
    end: pd.Timestamp
    categories: tuple[str, ...]
    wallets: tuple[str, ...]
    currency: str
    exclude_one_offs: bool
    last_date: pd.Timestamp | None = None  # the last date in the data (marks an unfinished period)
    first_date: pd.Timestamp | None = (
        None  # the first date in the data (no averages over empty months)
    )
    labels: tuple[str, ...] = ()  # label names; empty = no label filter (unlabeled rows count too)

    @classmethod
    def from_store(cls, store: dict) -> Filters:
        return cls(
            pd.Timestamp(store["start"]),
            pd.Timestamp(store["end"]),
            tuple(store.get("categories") or ()),
            tuple(store.get("wallets") or ()),
            store.get("currency", "uah"),
            bool(store.get("exclude_one_offs")),
            pd.Timestamp(store["last_date"]) if store.get("last_date") else None,
            pd.Timestamp(store["first_date"]) if store.get("first_date") else None,
            tuple(store.get("labels") or ()),
        )

    def rows(self, tx: pd.DataFrame) -> pd.DataFrame:
        """Income and expense rows for the selected period, categories, wallets and one-off switch."""
        return cache.rows(
            tx,
            self.start,
            self.end,
            self.categories,
            self.wallets,
            self.exclude_one_offs,
            self.labels,
        )

    def data_start(self) -> pd.Timestamp:
        """The start of the period, or the first date in the data if the period starts earlier."""
        return max(self.start, self.first_date) if self.first_date is not None else self.start

    def shown_end(self) -> pd.Timestamp:
        """The end of the period, or the last date in the data if the period is not over yet."""
        return min(self.end, self.last_date) if self.last_date is not None else self.end

    def full_months(self) -> list[pd.Timestamp]:
        """Months wholly inside the period and the data - the only ones an average per month counts."""
        return full_months(self.start, self.end, self.first_date, self.last_date)

    def partial_month(self) -> pd.Timestamp | None:
        """The first day of the last month when the data ends before the period does, else None."""
        if self.last_date is not None and self.end > self.last_date:
            return self.last_date.replace(day=1)
        return None

    def previous_period(self) -> tuple[pd.Timestamp, pd.Timestamp]:
        """The period of equal length right before, cut to the same number of days while
        the current one is not over (1-14 December -> 1-14 November)."""
        return comparable_period(self.start, self.end, self.last_date)

    def previous_rows(self, tx: pd.DataFrame) -> pd.DataFrame | None:
        """The same selection for ``previous_period``; None when the data does not reach that far back."""
        start, end = self.previous_period()
        if not data_covers(start, tx["date"].min()):
            return None
        return cache.rows(
            tx, start, end, self.categories, self.wallets, self.exclude_one_offs, self.labels
        )


def period_months(f: Filters, last_date: pd.Timestamp | None) -> list[pd.Timestamp]:
    """Calendar months of the period that the data covers (the first and the last may be cut)."""
    start = f.data_start()
    end = min(f.end, last_date) if last_date is not None else f.end
    return list(pd.date_range(start.replace(day=1), end, freq="MS")) if end >= start else []


def resolve_period(
    preset: str,
    last_date: pd.Timestamp,
    first_date: pd.Timestamp,
    custom_start=None,
    custom_end=None,
) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Turn a preset into [start, end]. "Last N months" are whole calendar months up to the data's last month."""
    last_date = pd.Timestamp(last_date).normalize()
    month_start = last_date.replace(day=1)
    month_end = month_start + pd.offsets.MonthEnd(0)
    if preset == "month":
        return month_start, month_end
    if preset in ("3m", "6m", "12m"):
        months = int(preset[:-1])
        return month_start - pd.DateOffset(months=months - 1), month_end
    if preset == "ytd":
        return pd.Timestamp(year=last_date.year, month=1, day=1), month_end
    if preset == "last_year":
        year = last_date.year - 1
        return pd.Timestamp(year=year, month=1, day=1), pd.Timestamp(year=year, month=12, day=31)
    if preset == "custom" and custom_start and custom_end:
        return pd.Timestamp(custom_start), pd.Timestamp(custom_end)
    return pd.Timestamp(first_date).replace(day=1), month_end


# Shown on hover: what each preset means ("12 міс" and "Цей рік" can give the same dates in December).
PRESET_HINTS = {
    "month": "Поточний календарний місяць",
    "3m": "Поточний місяць і 2 попередні, цілими місяцями",
    "6m": "Поточний місяць і 5 попередніх, цілими місяцями",
    "12m": "Поточний місяць і 11 попередніх, цілими місяцями (з 1-го числа)",
    "ytd": "З 1 січня поточного року",
    "last_year": "Увесь минулий рік, з 1 січня по 31 грудня",
    "all": "Усі дані, з першого місяця",
    "custom": "Свої дати початку й кінця",
}

DROPDOWN_LABELS = {
    "select_all": "Вибрати всі",
    "deselect_all": "Зняти всі",
    "search": "Пошук",
    "selected_count": "вибрано: {num_selected}",
}


def selection(value, everything) -> list:
    """What the multi-select means for filtering: all ticked (or none) -> no filter -> []."""
    chosen = list(value or [])
    if not chosen or set(everything) <= set(chosen):
        return []
    return chosen


def select_labels(value, everything, all_text: str, some_text: str) -> dict:
    """Dropdown labels: "Усі категорії" when every box is ticked, otherwise "Категорії: 3"."""
    all_ticked = not selection(value, everything)
    return {
        **DROPDOWN_LABELS,
        "selected_count": all_text if all_ticked else f"{some_text}: {{num_selected}}",
    }


def select_state(value, everything, all_text: str, some_text: str) -> tuple[dict, str]:
    """Labels and class for a multi-select. "Зняти всі" really unticks everything: the boxes stay empty
    and the field shows the placeholder, while for the numbers an empty choice still means "all"."""
    if not value:
        return select_labels(value, everything, all_text, some_text), "select-none"
    all_ticked = not selection(value, everything)
    return select_labels(value, everything, all_text, some_text), "select-all" if all_ticked else ""


def _segmented(id_: str, options: list[dict], value: str, class_name: str = "") -> dbc.RadioItems:
    """Radio buttons drawn as one segmented control (keyboard and screen readers still see radios)."""
    return dbc.RadioItems(
        id=id_,
        options=options,
        value=value,
        inline=True,
        className=f"seg {class_name}".strip(),
        inputClassName="btn-check",
        labelClassName="seg-btn",
        labelCheckedClassName="active",
    )


def label_options(tx: pd.DataFrame) -> list[str]:
    """Every tag name on income and expense rows, A to Z (case ignored)."""
    if "label_names" not in tx:
        return []
    rows = tx[tx["kind"].isin(["income", "expense"])]
    return sorted({n for names in rows["label_names"] for n in names}, key=str.casefold)


def tags_state(value) -> tuple[dict, str]:
    """Tags filter: nothing picked means no filter at all (untagged rows count too), so it reads "Усі теги"."""
    if not value:
        return {**DROPDOWN_LABELS, "selected_count": "Усі теги"}, "select-none"
    return {**DROPDOWN_LABELS, "selected_count": "Теги: {num_selected}"}, ""


# Filter wrappers that a page can dim when the filter has no effect there (page.IGNORED_FILTERS).
FILTER_WRAPPERS = {
    "categories": ("fw-categories", "filter-select", "категорії"),
    "wallets": ("fw-wallets", "filter-select", "гаманці"),
    "labels": ("fw-labels", "filter-select", "теги"),
    "one_offs": ("fw-one-offs", "filter-oneoff", "разові витрати"),
}
OFF_TITLE = "На цій сторінці цей фільтр не діє"


def ignored_state(ignored) -> tuple[list[str], list[str | None], str, str]:
    """Classes and hover titles of the filter wrappers, plus the note, for a page that ignores
    some filters. The filters stay clickable: the choice still counts on the other pages."""
    ignored = set(ignored or ())
    classes, titles, names = [], [], []
    for key, (_, base, name) in FILTER_WRAPPERS.items():
        off = key in ignored
        classes.append(f"{base} filter-off" if off else base)
        titles.append(OFF_TITLE if off else None)
        if off:
            names.append(name)
    if not names:
        return classes, titles, "", "filter-off-note d-none"
    return classes, titles, "На цій сторінці не діють: " + ", ".join(names), "filter-off-note"


def filter_bar(tx: pd.DataFrame, one_off_names: list[str]) -> html.Div:
    rows = tx[tx["kind"].isin(["income", "expense"])]
    categories = sorted(rows["category"].dropna().unique())
    tags = label_options(tx)
    wallets = sorted(tx["wallet"].unique())
    one_off_text = (
        ", ".join(one_off_names)
        if one_off_names
        else "список порожній, напиши Claude, щоб він додав пункти"
    )
    return html.Div(
        className="filter-bar",
        children=[
            html.Div(
                className="filter-row",
                children=[
                    _segmented(
                        "f-preset",
                        [
                            {"label": html.Span(v, title=PRESET_HINTS[k]), "value": k}
                            for k, v in PRESETS.items()
                        ],
                        "12m",
                        "seg-period",
                    ),
                    html.Div(id="f-period-text", className="filter-period-text"),
                    html.Div(
                        id="f-dates-wrap",
                        className="filter-dates",
                        children=dcc.DatePickerRange(
                            id="f-dates",
                            display_format="DD.MM.YYYY",
                            first_day_of_week=1,
                            min_date_allowed=tx["date"].min(),
                            max_date_allowed=tx["date"].max(),
                        ),
                    ),
                    html.Div(className="filter-spacer"),
                    _segmented(
                        "f-currency",
                        [{"label": "UAH", "value": "uah"}, {"label": "USD", "value": "usd"}],
                        "uah",
                        "seg-currency",
                    ),
                ],
            ),
            html.Div(
                className="filter-row",
                children=[
                    html.Div(
                        id="fw-categories",
                        className="filter-select",
                        children=dcc.Dropdown(
                            id="f-categories",
                            options=categories,
                            value=categories,
                            multi=True,
                            className="select-all",
                            placeholder="Усі категорії",
                            maxHeight=360,
                            labels=select_labels(
                                categories, categories, "Усі категорії", "Категорії"
                            ),
                        ),
                    ),
                    html.Div(
                        id="fw-wallets",
                        className="filter-select",
                        children=dcc.Dropdown(
                            id="f-wallets",
                            options=wallets,
                            value=wallets,
                            multi=True,
                            className="select-all",
                            placeholder="Усі гаманці",
                            maxHeight=360,
                            labels=select_labels(wallets, wallets, "Усі гаманці", "Гаманці"),
                        ),
                    ),
                    # Tags are a layer of their own, next to categories: empty = every transaction, tagged or not.
                    html.Div(
                        id="fw-labels",
                        className="filter-select",
                        children=dcc.Dropdown(
                            id="f-labels",
                            options=tags,
                            value=[],
                            multi=True,
                            placeholder="Усі теги",
                            maxHeight=360,
                            labels=tags_state([])[0],
                        ),
                    ),
                    # The list of one-offs is shown right next to the toggle, never hidden.
                    html.Div(
                        id="fw-one-offs",
                        className="filter-oneoff",
                        children=[
                            html.Span(
                                f"Разові витрати ({len(one_off_names)})",
                                className="filter-oneoff-title",
                            ),
                            _segmented(
                                "f-one-offs",
                                [
                                    {"label": "Враховувати", "value": "include"},
                                    {"label": "Без разових", "value": "exclude"},
                                ],
                                "include",
                                "seg-oneoff",
                            ),
                            html.Div(
                                one_off_text, className="filter-oneoff-list", title=one_off_text
                            ),
                        ],
                    ),
                ],
            ),
            html.Div(id="f-off-note", className="filter-off-note d-none"),
            dcc.Store(id="filters"),
        ],
    )
