"""Savings page ("Де зекономити"): where spending grew and what going back would save.

Blocks, top to bottom:
- KPI tiles: possible saving per month (and per year), number of recommendations, average monthly expenses.
- Recommendations, largest saving first: what grew, by how much, more purchases vs pricier purchases,
  what grew inside, and a small "before / now" bar pair. Subscription duplicates go here too.
- Facts without an estimate: new spending, rent and utilities, new subscriptions.
- How it is counted.

Calculations live in ``findash.savings``. The period, categories, wallets and currency filters apply.
One-off expenses are never counted, whatever the one-off switch says.
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
import pandas as pd
from dash import Input, Output, html, no_update

from ...savings import MIN_GROWTH, MIN_SHARE, Savings
from .. import cache
from ..components import card, kpi_tile, method_details
from ..filters import Filters
from ..fmt import kpi_money, money, percent, signed_money

TITLE = "Де зекономити"
# one-offs never count here (they are not habits), so the one-off switch is dimmed
IGNORED_FILTERS = frozenset({"one_offs"})

LEVEL_WORDS = {"category": "Категорія", "label": "Тег", "subscription": "Підписка"}


def _per_month(value: float, currency: str) -> str:
    return f"{money(value, currency)}/міс"


def _period(start: pd.Timestamp, end: pd.Timestamp) -> str:
    return f"{start:%d.%m.%Y} - {end:%d.%m.%Y}"


def _count(value: float) -> str:
    text = f"{value:.1f}".replace(".", ",")
    return text.removesuffix(",0")


# ---------- KPI tiles ----------


def kpi_tiles(res: Savings, currency: str) -> dbc.Row:
    n = len(res.recommendations)
    if n:
        saving_sub = (
            f"≈ {money(res.total * 12, currency)} на рік, якщо повернутися до рівня порівняння"
        )
        share = percent(res.total / res.monthly_expense) if res.monthly_expense else "-"
        count_sub = f"разом {share} середніх витрат на місяць"
    else:
        saving_sub = "Немає статей, які помітно виросли"
        count_sub = "Дивись факти нижче"
    return dbc.Row(
        className="g-3 mb-3",
        children=[
            kpi_tile(
                "Можлива економія",
                _per_month(res.total, currency) if n else "-",
                saving_sub,
                "savings-kpi-total",
            ),
            kpi_tile("Рекомендацій", str(n), count_sub, "savings-kpi-count"),
            kpi_tile(
                "Витрати на місяць без разових",
                kpi_money(res.monthly_expense, currency),
                "у середньому за повні місяці вибраного періоду",
                "savings-kpi-monthly",
            ),
        ],
    )


# ---------- recommendations ----------


def _bars(before: float, now: float, currency: str) -> html.Div:
    """Two inline bars on one scale: was and now, per month."""
    top = max(before, now) or 1.0
    row = [("було", before, "savings-bar-before"), ("стало", now, "savings-bar-now")]
    return html.Div(
        className="savings-bars",
        children=[
            html.Div(
                className="savings-bar-row",
                children=[
                    html.Span(name, className="savings-bar-name"),
                    html.Div(
                        className="savings-bar-track",
                        children=html.Div(
                            className=cls, style={"width": f"{100 * value / top:.1f}%"}
                        ),
                    ),
                    html.Span(_per_month(value, currency), className="savings-bar-value"),
                ],
            )
            for name, value, cls in row
        ],
    )


def _growth_card(rec, currency: str) -> html.Div:
    title = rec.item if rec.level == "category" else f"{rec.item} (тег, у {rec.category})"
    why = [
        html.Div(
            f"Було {_per_month(rec.before.amount, currency)}, стало {_per_month(rec.now.amount, currency)} "
            f"({percent(rec.growth, signed=True)})."
        )
    ]
    if rec.count_effect is not None:
        why.append(
            html.Div(
                f"Покупок на місяць: {_count(rec.before.count)} → {_count(rec.now.count)} "
                f"({signed_money(rec.count_effect, currency)}/міс). Середній чек: {money(rec.before.check, currency)} → "
                f"{money(rec.now.check, currency)} ({signed_money(rec.check_effect, currency)}/міс)."
            )
        )
    if rec.drivers:
        items = ", ".join(f"{name} +{money(v, currency)}" for name, v in rec.drivers)
        why.append(html.Div(f"Найбільше виросло: {items} на місяць."))
    return _rec_card(
        title,
        rec.saving,
        currency,
        why,
        _bars(rec.before.amount, rec.now.amount, currency),
        "Економія, якщо повернутися до рівня порівняння",
    )


def _overlap_card(rec, currency: str) -> html.Div:
    d = rec.details
    why = [
        html.Div(
            f"{d['bundle']} ({money(d['bundle_price'], currency)}, оплата {d['bundle_date']:%d.%m.%Y}) "
            f"уже включає {rec.item}, але {rec.item} оплачено окремо {d['service_date']:%d.%m.%Y} "
            f"({money(d.get('service_price', rec.saving), currency)}"
            + (
                f", оплата раз на {d['months']} міс., тобто {money(rec.saving, currency)}/міс"
                if d.get("months", 1) > 1
                else ""
            )
            + ")."
        ),
        html.Div(
            "Якщо пакет ще активний, це дубль. Якщо ти перейшов з пакета на окрему підписку, "
            "усе гаразд, і цю пораду можна ігнорувати."
        ),
    ]
    return _rec_card(
        f"{rec.item}: можливий дубль підписки",
        rec.saving,
        currency,
        why,
        None,
        "Ціна окремої підписки",
    )


def _rec_card(
    title: str, saving: float, currency: str, why: list, chart, saving_hint: str
) -> html.Div:
    return html.Div(
        className="savings-rec",
        children=[
            html.Div(
                className="savings-rec-main",
                children=[
                    html.H6(title, className="savings-rec-title"),
                    html.Div(why, className="savings-rec-why"),
                ],
            ),
            html.Div(
                className="savings-rec-side",
                children=[
                    html.Div(f"до {_per_month(saving, currency)}", className="savings-rec-saving"),
                    html.Div(saving_hint, className="kpi-sub"),
                    chart,
                ],
            ),
        ],
    )


def recommendations(res: Savings, currency: str) -> html.Div:
    if not res.recommendations:
        return html.Div(
            "За вибраний період немає статей, які виросли помітно "
            f"(на {percent(MIN_GROWTH)} і більше від {percent(MIN_SHARE)} середніх витрат на місяць).",
            className="text-muted small",
        )
    cards = [
        _overlap_card(r, currency) if r.kind == "overlap" else _growth_card(r, currency)
        for r in res.recommendations
    ]
    return html.Div(cards, className="savings-recs")


# ---------- facts without an estimate ----------


def _fact_row(rec, currency: str) -> html.Tr:
    if rec.level == "subscription":
        d = rec.details
        what = f"Нова підписка, перший платіж {d['first']:%d.%m.%Y}"
        value = f"остання оплата {money(d['last_price'], currency)}"
        note = "Раніше за період порівняння платежів не було."
    else:
        what = f"{LEVEL_WORDS.get(rec.level, '')}: нова стаття" + (
            f" (у {rec.category})" if rec.level == "label" else ""
        )
        value = _per_month(rec.now.amount, currency)
        note = "Майже не було в періоді порівняння, тож порівнювати нема з чим."
    return html.Tr(
        [
            html.Td(rec.item, className="savings-fact-name"),
            html.Td(what),
            html.Td(value, className="text-end text-nowrap"),
            html.Td(note, className="text-muted"),
        ]
    )


def facts(res: Savings, currency: str) -> html.Div:
    if not res.notes:
        return html.Div("Нічого нового за вибраний період.", className="text-muted small")
    head = html.Thead(
        html.Tr(
            [
                html.Th("Що"),
                html.Th("Зміна"),
                html.Th("Сума", className="text-end"),
                html.Th("Чому без оцінки"),
            ]
        )
    )
    body = html.Tbody([_fact_row(r, currency) for r in res.notes])
    return html.Div(
        dbc.Table([head, body], size="sm", className="savings-table mb-0"),
        className="savings-table-wrap",
    )


def method_note(res: Savings) -> str:
    base = _period(*res.baseline)
    return (
        f"Порівняння: вибраний період проти {base} (для періодів до року - той самий відрізок рік тому, щоб "
        f"не плутати сезони). Суми - на місяць, лише за повні місяці: неповний перший і незавершений останній не враховано. "
        f"Рекомендація з'являється, коли стаття виросла щонайменше на {percent(MIN_GROWTH)} і на "
        f"{percent(MIN_SHARE)} середніх витрат на місяць. Економія - це скільки на місяць дасть повернення до "
        f"рівня порівняння, нічого понад це не припускається. Усі категорії - на однакових правилах "
        f"(це підказка, де варто придивитися, а не вимога). Разові витрати не враховуються ніколи. Дублі підписок - "
        f"сервіси, які вже входять у пакет (щоб додати пакет, напиши Claude)."
    )


def not_comparable(res: Savings) -> html.Div:
    if res.reason == "short":
        text = "Обери період від 3 місяців: за один місяць порівняння надто випадкове."
    else:
        text = (
            f"Для порівняння бракує даних за {_period(*res.baseline)}. Обери період, для якого є дані "
            "за той самий відрізок рік тому (наприклад, 12 міс)."
        )
    return html.Div(text, className="savings-warning")


# ---------- layout and callbacks ----------


def layout():
    return html.Div(
        id="savings-body",
        children=[
            html.H1(TITLE, className="page-title mb-1"),
            html.Div(id="savings-subtitle", className="text-muted mb-3"),
            html.Div(id="savings-warning"),
            html.Div(id="savings-kpis"),
            html.Div(
                className="mb-3",
                children=card(
                    "savings",
                    "Рекомендації",
                    "найбільша економія зверху",
                    html.Div(id="savings-recs"),
                ),
            ),
            html.Div(
                className="mb-3",
                children=card(
                    "savings",
                    "Що змінилося, але без оцінки",
                    "факти для контексту",
                    html.Div(id="savings-facts"),
                ),
            ),
            html.Div(id="savings-method"),
        ],
    )


def compute(data, f: Filters, last_date: pd.Timestamp | None) -> Savings:
    return cache.savings(
        data, f.categories, f.wallets, f.currency, f.start, f.end, last_date, f.labels
    )


def register(app, data):
    @app.callback(
        Output("savings-subtitle", "children"),
        Output("savings-warning", "children"),
        Output("savings-kpis", "children"),
        Output("savings-recs", "children"),
        Output("savings-facts", "children"),
        Output("savings-method", "children"),
        Input("filters", "data"),
    )
    @cache.memo
    def update_page(store):
        if not store:
            return (no_update,) * 6
        f = Filters.from_store(store)
        last = f.last_date
        res = compute(data, f, last)
        cur = f.currency
        shown = res.period or (f.start, min(f.end, last) if last is not None else f.end)
        subtitle = (
            f"Що виросло за {_period(*shown)} "
            f"порівняно з {_period(*res.baseline)}, і скільки дасть повернення до того рівня. "
            "Разові витрати не враховуються."
        )
        warning = not_comparable(res) if not res.comparable else None
        return (
            subtitle,
            warning,
            kpi_tiles(res, cur),
            recommendations(res, cur),
            facts(res, cur),
            method_details(method_note(res)),
        )
