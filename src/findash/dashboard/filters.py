"""Global filters shared by every page: period, categories, wallets, currency, one-offs."""

from __future__ import annotations

from dataclasses import dataclass

import dash_bootstrap_components as dbc
import pandas as pd
from dash import dcc, html

from ..metrics import filter_tx, previous_period

PRESETS = {
    "month": "Цей місяць",
    "3m": "Останні 3 місяці",
    "6m": "Останні 6 місяців",
    "12m": "Останні 12 місяців",
    "ytd": "З початку року",
    "last_year": "Минулий рік",
    "all": "Увесь час",
    "custom": "Свій діапазон",
}


@dataclass(frozen=True)
class Filters:
    start: pd.Timestamp
    end: pd.Timestamp
    categories: tuple[str, ...]
    wallets: tuple[str, ...]
    currency: str
    exclude_one_offs: bool

    @classmethod
    def from_store(cls, store: dict) -> "Filters":
        return cls(pd.Timestamp(store["start"]), pd.Timestamp(store["end"]),
                   tuple(store.get("categories") or ()), tuple(store.get("wallets") or ()),
                   store.get("currency", "uah"), bool(store.get("exclude_one_offs")))

    def rows(self, tx: pd.DataFrame) -> pd.DataFrame:
        """Income and expense rows for the selected period, categories, wallets and one-off switch."""
        return filter_tx(tx, self.start, self.end, self.categories, self.wallets, self.exclude_one_offs)

    def previous_rows(self, tx: pd.DataFrame) -> pd.DataFrame:
        """The same selection for the period of equal length right before (for comparisons)."""
        start, end = previous_period(self.start, self.end)
        return filter_tx(tx, start, end, self.categories, self.wallets, self.exclude_one_offs)


def resolve_period(preset: str, last_date: pd.Timestamp, first_date: pd.Timestamp,
                   custom_start=None, custom_end=None) -> tuple[pd.Timestamp, pd.Timestamp]:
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


def filter_bar(tx: pd.DataFrame, one_off_names: list[str]) -> html.Div:
    rows = tx[tx["kind"].isin(["income", "expense"])]
    categories = sorted(rows["category"].dropna().unique())
    wallets = sorted(tx["wallet"].unique())
    one_off_text = ("; ".join(one_off_names) if one_off_names
                    else "список порожній, додай пункти в one_offs.yaml")
    return html.Div(className="filter-bar", children=[
        dbc.Row(className="g-2 align-items-end", children=[
            dbc.Col(md=2, children=[
                dbc.Label("Період", className="small"),
                dcc.Dropdown(id="f-preset", options=[{"label": v, "value": k} for k, v in PRESETS.items()],
                             value="12m", clearable=False),
            ]),
            dbc.Col(md=3, children=[
                dbc.Label("Дати", className="small"),
                dcc.DatePickerRange(id="f-dates", display_format="DD.MM.YYYY", first_day_of_week=1,
                                    min_date_allowed=tx["date"].min(), max_date_allowed=tx["date"].max()),
            ]),
            dbc.Col(md=2, children=[
                dbc.Label("Категорії", className="small"),
                dcc.Dropdown(id="f-categories", options=categories, multi=True, placeholder="Усі"),
            ]),
            dbc.Col(md=2, children=[
                dbc.Label("Гаманці", className="small"),
                dcc.Dropdown(id="f-wallets", options=wallets, multi=True, placeholder="Усі"),
            ]),
            dbc.Col(md=1, children=[
                dbc.Label("Валюта", className="small"),
                dbc.RadioItems(id="f-currency", options=[{"label": "UAH", "value": "uah"},
                                                         {"label": "USD", "value": "usd"}],
                               value="uah", inline=True),
            ]),
            dbc.Col(md=2, children=[
                dbc.Switch(id="f-one-offs", label="Без разових витрат", value=False),
            ]),
        ]),
        # Max asked for the list of one-offs to be visible next to the toggle, not hidden.
        html.Div(className="small text-muted mt-1", children=[
            html.Strong(f"Разові витрати ({len(one_off_names)}): "), one_off_text,
        ]),
        dcc.Store(id="filters"),
    ])
