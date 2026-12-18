"""Dynamics page: how income, expenses and savings change over time.

- KPI cards: accumulated net for the period, 12-month savings rate, income and
  expense growth year over year.
- Accumulated net ("накопичене нетто", not an account balance).
- Income vs expenses over rolling 12 months and the 12-month savings rate.
- Growth rates: each 12-month window vs the same window a year earlier.
- Year over year table over the same span of every year (01.01 - day of the last data).
- Seasonality heat map: each month vs the average month of its year.
- Expense categories that changed most, this year vs last year over the same span.

The period filter picks what the charts show. Rolling windows and year-over-year
comparisons also use the months before the period, with the same category,
wallet and one-off filters. All calculations are in ``findash.dynamics``.
"""

from __future__ import annotations

import math

import pandas as pd
import plotly.graph_objects as go
from dash import Input, Output, dcc, html
from dash.exceptions import PreventUpdate

from ... import dynamics as dyn
from .. import cache, fmt
from ..components import delta, framed, graph, kpi_card, method_details
from ..filters import Filters
from ..fmt import MONTHS, month_label
from ..theme import T, _mix, money_axis, style_figure, themed

TITLE = "Динаміка"

TOP_CHANGES = 5
MIN_TREND_MONTHS = 24


def _nan(v) -> float | None:
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)


def _signed_money(value: float, currency: str, compact: bool = True) -> str:
    text = fmt.money(value, currency, compact=compact)
    return text if text.startswith("-") or abs(value) < 0.5 else "+" + text


def _empty(text: str, height: int = 300) -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(
        text=text,
        showarrow=False,
        x=0.5,
        y=0.5,
        xref="paper",
        yref="paper",
        font={"color": T.text_2},
    )
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return framed(fig, height)


def _pad_x(fig: go.Figure, n: int) -> None:
    """Keep a short series from stretching across the whole chart."""
    if n < 6:
        pad = (6 - n) / 2
        fig.update_xaxes(range=[-0.5 - pad, n - 0.5 + pad])


# ---------------------------------------------------------------- KPI cards


def _delta(text: str, good: bool | None = None, up: bool | None = None) -> html.Span:
    return delta(text, good, up, "dynamics-delta", "dynamics")


def _kpi(label: str, value: str, sub, card_id: str) -> html.Div:
    return kpi_card(label, value, sub, card_id, "dynamics-kpi kpi-card")


def _year_ago(roll: pd.DataFrame, month: pd.Timestamp, col: str) -> float | None:
    hit = roll.loc[roll["month"] == month - pd.DateOffset(years=1), col]
    return _nan(hit.iloc[0]) if not hit.empty else None


def kpi_cards(
    summary: dyn.CumulativeSummary | None,
    roll: pd.DataFrame,
    yoy: pd.DataFrame,
    currency: str,
    expense_only: bool,
) -> list:
    no_income = "у вибраних категоріях немає доходів"
    cards = []
    if summary is None:
        cards.append(_kpi("Накопичене нетто за період", "-", "немає даних", "dynamics-kpi-cum"))
    else:
        sub = (
            f"пік {_signed_money(summary.peak, currency)} у {month_label(summary.peak_month)}"
            if summary.since_peak < -0.5
            else "зараз на піку"
        )
        cards.append(
            _kpi(
                "Накопичене нетто за період",
                fmt.kpi_money(summary.end, currency, signed=True),
                sub,
                "dynamics-kpi-cum",
            )
        )

    last = roll.iloc[-1] if not roll.empty else None
    rate = _nan(last["savings_rate"]) if last is not None else None
    if expense_only or rate is None:
        cards.append(
            _kpi(
                "Норма заощаджень, ковзні 12 міс.",
                "-",
                no_income if expense_only else "замало даних",
                "dynamics-kpi-rate",
            )
        )
    else:
        before = _year_ago(roll, last["month"], "savings_rate")
        sub = [html.Span(f"по {month_label(last['month'])} ", className="dynamics-hint")]
        if before is not None:
            pp = round((rate - before) * 100)
            sub.append(
                _delta(
                    f"{'+' if pp > 0 else ''}{pp} п.п. за рік" if pp else "як рік тому",
                    (pp > 0) if pp else None,
                    (pp > 0) if pp else None,
                )
            )
        cards.append(
            _kpi("Норма заощаджень, ковзні 12 міс.", fmt.percent(rate), sub, "dynamics-kpi-rate")
        )

    row = yoy.iloc[-1] if len(yoy) >= 2 else None
    prev = yoy.iloc[-2] if len(yoy) >= 2 else None
    for kind, label, up_good, cid in (
        ("income", "Доходи, рік до року", True, "dynamics-kpi-income"),
        ("expense", "Витрати, рік до року", False, "dynamics-kpi-expense"),
    ):
        g = _nan(row[f"{kind}_growth"]) if row is not None else None
        if kind == "income" and expense_only:
            cards.append(_kpi(label, "-", no_income, cid))
        elif g is None:
            cards.append(_kpi(label, "-", "замало даних для порівняння", cid))
        else:
            year = int(row["year"])
            sub = [
                _delta("ріст" if g > 0 else "спад", (g > 0) == up_good, g > 0),
                html.Span(
                    f" {fmt.money(row[kind], currency, compact=True)} за "
                    f"{row['start']:%d.%m}-{row['end']:%d.%m}.{year}, "
                    f"у {year - 1}: {fmt.money(prev[kind], currency, compact=True)}",
                    className="dynamics-hint",
                ),
            ]
            cards.append(_kpi(label, fmt.percent(g, signed=True), sub, cid))
    return cards


# ---------------------------------------------------------------- accumulated net


def cumulative_title(
    summary: dyn.CumulativeSummary | None, start: pd.Timestamp, currency: str
) -> str:
    if summary is None:
        return "Накопичене нетто"
    text = f"Накопичене нетто з {start:%d.%m.%Y}: {_signed_money(summary.end, currency)}"
    if summary.since_peak < -0.5:
        text += (
            f", на {fmt.money(-summary.since_peak, currency, compact=True)} нижче піку "
            f"({month_label(summary.peak_month)})"
        )
    return text


def cumulative_figure(
    cum: pd.DataFrame, currency: str, partial_month: pd.Timestamp | None
) -> go.Figure:
    if cum.empty:
        return _empty("Немає доходів і витрат за вибраний період", 340)
    x = [month_label(m) for m in cum["month"]]
    partial = [partial_month is not None and m == partial_month for m in cum["month"]]
    hover = [
        f"Накопичено: {_signed_money(c, currency, False)}<br>За місяць: {_signed_money(n, currency, False)}"
        + ("<br>(неповний місяць)" if p else "")
        for c, n, p in zip(cum["cumulative"], cum["net"], partial)
    ]
    fig = go.Figure()
    # monthly net as quiet bars under the line: shows which months pushed it up or down
    fig.add_bar(
        name="Нетто за місяць",
        x=x,
        y=cum["net"],
        hoverinfo="skip",
        marker={
            "color": [_mix(T.income if v >= 0 else T.expense, T.surface, 0.55) for v in cum["net"]]
        },
    )
    fig.add_scatter(
        name="Накопичене нетто",
        x=x,
        y=cum["cumulative"],
        mode="lines+markers",
        line={"color": T.text, "width": 2},
        marker={
            "size": 7,
            "color": [T.surface if p else T.text for p in partial],
            "line": {"color": T.text, "width": 2},
        },
        customdata=hover,
        hovertemplate="%{customdata}<extra></extra>",
    )
    peak = cum["cumulative"].idxmax()
    if cum["cumulative"].iloc[-1] < cum.loc[peak, "cumulative"] - 0.5:
        fig.add_annotation(
            x=x[peak],
            y=cum.loc[peak, "cumulative"],
            text="пік",
            showarrow=False,
            yshift=14,
            font={"size": 11, "color": T.text_2},
        )
    # one line, bars explained in the caption: no legend (a bar swatch would take one month's colour)
    fig.update_layout(hovermode="x unified", bargap=0.35, showlegend=False)
    fig.update_xaxes(tickangle=0, nticks=12)
    low = min(0.0, cum["net"].min(), cum["cumulative"].min())
    high = max(cum["net"].max(), cum["cumulative"].max())
    money_axis(fig, low, high, currency)
    _pad_x(fig, len(x))
    return framed(fig, 340)


# ---------------------------------------------------------------- rolling 12 months


def rolling_title(roll: pd.DataFrame, expense_only: bool) -> str:
    if roll.empty:
        return "Доходи і витрати за ковзні 12 місяців"
    last = roll.iloc[-1]
    if expense_only:
        return f"Витрати за 12 місяців по {month_label(last['month'])}"
    ratio = _nan(last["ratio"])
    if ratio is None:
        return "Доходи і витрати за ковзні 12 місяців"
    text = f"За 12 місяців по {month_label(last['month'])} витрати - {fmt.percent(ratio)} доходів"
    before = _year_ago(roll, last["month"], "ratio")
    return text + (f" (рік тому {fmt.percent(before)})" if before is not None else "")


def rolling_figure(roll: pd.DataFrame, currency: str, expense_only: bool) -> go.Figure:
    if roll.empty:
        return _empty("Для ковзних 12 місяців потрібно 12 повних місяців даних")
    x = [month_label(m) for m in roll["month"]]
    fig = go.Figure()
    series = (
        [("expense", "Витрати", T.expense)]
        if expense_only
        else [("income", "Доходи", T.income), ("expense", "Витрати", T.expense)]
    )
    for col, name, color in series:
        fig.add_scatter(
            name=name,
            x=x,
            y=roll[col],
            mode="lines",
            line={"color": color, "width": 2},
            customdata=[fmt.money(v, currency) for v in roll[col]],
            hovertemplate="%{customdata}",
        )
    fig.update_layout(hovermode="x unified")
    fig.update_xaxes(tickangle=0, nticks=6)
    fig.update_yaxes(rangemode="tozero")
    cols = ["expense"] if expense_only else ["income", "expense"]
    money_axis(fig, 0.0, float(roll[cols].max().max()), currency)
    _pad_x(fig, len(x))
    return framed(fig, 300)


def savings_title(roll: pd.DataFrame) -> str:
    shown = roll.dropna(subset=["savings_rate"])
    if shown.empty:
        return "Норма заощаджень за 12 місяців"
    first, last = shown.iloc[0], shown.iloc[-1]
    if len(shown) == 1:
        return f"Норма заощаджень за 12 місяців: {fmt.percent(last['savings_rate'])}"
    return (
        f"Норма заощаджень за 12 місяців: {fmt.percent(first['savings_rate'])} "
        f"({month_label(first['month'])}) → {fmt.percent(last['savings_rate'])} ({month_label(last['month'])})"
    )


def savings_figure(roll: pd.DataFrame, expense_only: bool) -> go.Figure:
    shown = roll.dropna(subset=["savings_rate"])
    if expense_only:
        return _empty("У вибраних категоріях немає доходів, норму заощаджень не порахувати")
    if shown.empty:
        return _empty("Для норми заощаджень за 12 місяців потрібно 12 повних місяців даних")
    x = [month_label(m) for m in shown["month"]]
    fig = go.Figure()
    fig.add_scatter(
        name="Норма заощаджень",
        x=x,
        y=shown["savings_rate"],
        mode="lines",
        line={"color": T.income, "width": 2},
        customdata=[fmt.percent(v) for v in shown["savings_rate"]],
        hovertemplate="%{customdata}",
    )
    fig.update_layout(hovermode="x unified", showlegend=False)
    fig.update_yaxes(tickformat=".0%", zeroline=True, rangemode="tozero")
    fig.update_xaxes(tickangle=0, nticks=6)
    _pad_x(fig, len(x))
    return framed(fig, 300)


# ---------------------------------------------------------------- growth


def growth_title(roll: pd.DataFrame, expense_only: bool) -> str:
    shown = roll.dropna(subset=["expense_growth"])
    if shown.empty:
        return "Темпи росту: 12 місяців до тих самих 12 місяців роком раніше"
    last = shown.iloc[-1]
    exp, inc = _nan(last["expense_growth"]), _nan(last["income_growth"])
    when = f"по {month_label(last['month'])}"
    if expense_only or inc is None:
        return f"Витрати за 12 місяців {when}: {fmt.percent(exp, signed=True)} до року раніше"
    if exp > inc:
        verb = "ростуть швидше за доходи"
    elif exp < inc:
        verb = "ростуть повільніше за доходи"
    else:
        verb = "ростуть так само, як доходи"
    return (
        f"Витрати {verb}: {fmt.percent(exp, signed=True)} проти {fmt.percent(inc, signed=True)} "
        f"(12 міс. {when} до року раніше)"
    )


def growth_figure(roll: pd.DataFrame, expense_only: bool) -> go.Figure:
    shown = roll.dropna(subset=["expense_growth", "income_growth"], how="all")
    if shown.empty:
        return _empty("Для темпів росту потрібно 24 повні місяці даних")
    x = [month_label(m) for m in shown["month"]]
    fig = go.Figure()
    series = (
        [("expense_growth", "Витрати", T.expense)]
        if expense_only
        else [("income_growth", "Доходи", T.income), ("expense_growth", "Витрати", T.expense)]
    )
    for col, name, color in series:
        fig.add_scatter(
            name=name,
            x=x,
            y=shown[col],
            mode="lines",
            line={"color": color, "width": 2},
            customdata=[fmt.percent(_nan(v), signed=True) for v in shown[col]],
            hovertemplate="%{customdata}",
        )
    fig.update_layout(hovermode="x unified")
    fig.update_yaxes(tickformat="+.0%", zeroline=True, zerolinewidth=1.5)
    fig.update_xaxes(tickangle=0, nticks=6)
    _pad_x(fig, len(x))
    return framed(fig, 300)


# ---------------------------------------------------------------- year over year


def yoy_view(yoy: pd.DataFrame, currency: str, expense_only: bool) -> html.Div:
    if yoy.empty:
        return html.Div(
            "Немає жодного року, який дані покривають з 1 січня.", className="dynamics-caption"
        )

    def growth(v, up_good):
        v = _nan(v)
        if v is None:
            return "-"
        return html.Span(
            fmt.percent(v, signed=True),
            className="dynamics-good" if (v > 0) == up_good else "dynamics-bad",
        )

    head = (
        ["Рік", "Витрати", "ріст"]
        if expense_only
        else ["Рік", "Доходи", "ріст", "Витрати", "ріст", "Нетто", "Норма"]
    )
    rows = []
    for r in yoy.itertuples():
        cells = [html.Td(str(r.year))]
        if not expense_only:
            cells += [
                html.Td(fmt.money(r.income, currency, compact=True)),
                html.Td(growth(r.income_growth, True)),
            ]
        cells += [
            html.Td(fmt.money(r.expense, currency, compact=True)),
            html.Td(growth(r.expense_growth, False)),
        ]
        if not expense_only:
            cells += [
                html.Td(fmt.money(r.net, currency, compact=True)),
                html.Td(fmt.percent(_nan(r.savings_rate))),
            ]
        rows.append(html.Tr(cells))
    span = f"{yoy['start'].iloc[-1]:%d.%m}-{yoy['end'].iloc[-1]:%d.%m}"
    return html.Div(
        [
            html.Table(
                [html.Thead(html.Tr([html.Th(h) for h in head])), html.Tbody(rows)],
                className="table table-sm dynamics-table",
            ),
            html.Div(
                f"Кожен рік - за той самий проміжок {span}, щоб неповний рік порівнювався чесно. "
                "Роки, які дані не покривають з 1 січня, не показані.",
                className="dynamics-caption",
            ),
        ]
    )


def yoy_title(yoy: pd.DataFrame, expense_only: bool) -> str:
    if len(yoy) < 2:
        return "Рік до року"
    last = yoy.iloc[-1]
    exp = _nan(last["expense_growth"])
    if exp is None:
        return "Рік до року"
    if expense_only:
        return f"Рік до року: витрати {fmt.percent(exp, signed=True)} у {int(last['year'])}"
    inc = _nan(last["income_growth"])
    return (
        f"Рік до року: доходи {fmt.percent(inc, signed=True)}, витрати {fmt.percent(exp, signed=True)} "
        f"у {int(last['year'])}"
    )


# ---------------------------------------------------------------- seasonality


def _diverging(steps: int = 9) -> list[list]:
    """less (cool) -> neutral surface -> more (warm), for "below / above an average month"."""
    mid = T.surface_2
    half = steps // 2
    out = []
    for i in range(steps):
        if i < half:
            c = _mix(T.less, mid, i / half)
        elif i == half:
            c = mid
        else:
            c = _mix(mid, T.more, (i - half) / half)
        out.append([i / (steps - 1), c])
    return out


def _times(v: float) -> str:
    return f"x{v:.2f}".replace(".", ",")


def seasonality_title(s: dyn.Seasonality) -> str:
    avg = s.average.dropna()
    if avg.empty:
        return "Сезонність витрат: місяць проти середнього місяця свого року"
    hi, lo = avg.idxmax(), avg.idxmin()
    n = len(s.complete_years)
    if n == 1:
        return (
            f"У {s.complete_years[0]} найдорожчий місяць - {MONTHS[hi - 1]} ({_times(avg[hi])} до середнього), "
            f"найдешевший - {MONTHS[lo - 1]} ({_times(avg[lo])})"
        )
    return (
        f"Найдорожчий місяць - {MONTHS[hi - 1]} ({_times(avg[hi])} до середнього), "
        f"найдешевший - {MONTHS[lo - 1]} ({_times(avg[lo])}), середнє за {n} повн. р."
    )


def seasonality_figure(s: dyn.Seasonality, currency: str) -> go.Figure:
    expense = s.expense.dropna(how="all")
    if expense.empty:
        return _empty("Немає витрат за вибрані роки", 260)
    years = list(expense.index)
    index = s.index.loc[years]
    labels = [str(y) for y in years]
    z = [
        [
            None if pd.isna(v) else max(-1.0, min(1.0, math.log2(v))) if v > 0 else -1.0
            for v in index.loc[y]
        ]
        for y in years
    ]
    text, hover = [], []
    for y in years:
        t_row, h_row = [], []
        for mo in range(1, 13):
            v, i = expense.loc[y, mo], index.loc[y, mo]
            if pd.isna(v):
                t_row.append("")
                h_row.append(f"{MONTHS[mo - 1]} {y}: немає даних")
                continue
            mark = "*" if (y, mo) in s.partial else ""
            t_row.append(fmt.money(v, currency, compact=True).replace(f"{fmt.NBSP}грн", "") + mark)
            idx = (
                f"{_times(i)} до середнього місяця"
                if not pd.isna(i)
                else "замало місяців у році для порівняння"
            )
            h_row.append(
                f"<b>{MONTHS[mo - 1]} {y}</b>{' (неповний)' if mark else ''}<br>"
                f"{fmt.money(v, currency)}<br>{idx}"
            )
        text.append(t_row)
        hover.append(h_row)
    avg = s.average.reindex(range(1, 13))
    if avg.notna().any():
        labels.append("Середнє")
        z.append([None if pd.isna(v) else max(-1.0, min(1.0, math.log2(v))) for v in avg])
        text.append([_times(v) if not pd.isna(v) else "" for v in avg])
        hover.append(
            [
                f"<b>{MONTHS[mo - 1]}</b>, середнє за {len(s.complete_years)} повн. р.<br>"
                + (f"{_times(v)} до середнього місяця" if not pd.isna(v) else "-")
                for mo, v in zip(range(1, 13), avg)
            ]
        )
    # cells without an index (a year with too few months) are drawn neutral but keep their amount
    z = [[0.0 if (v is None and t) else v for v, t in zip(zr, tr)] for zr, tr in zip(z, text)]
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=MONTHS,
            y=labels,
            zmin=-1,
            zmax=1,
            colorscale=_diverging(),
            showscale=False,
            text=text,
            texttemplate="%{text}",
            textfont={"size": 10, "color": T.text},
            hovertext=hover,
            hoverinfo="text",
            xgap=2,
            ygap=2,
        )
    )
    fig.update_yaxes(autorange="reversed", ticks="", type="category")
    fig.update_xaxes(side="top", ticks="")
    return style_figure(
        fig, height=60 + 34 * len(labels), margin={"l": 10, "r": 10, "t": 30, "b": 10}
    )


# ---------------------------------------------------------------- biggest changes


def changes_title(ch: pd.DataFrame, year: int | None) -> str:
    if year is None or ch.empty:
        return "Що змінилось найбільше"
    up = ch[ch["change"] > 0]
    if up.empty:
        return f"Що змінилось найбільше: {year} до {year - 1}"
    top = up.iloc[0]
    return f"Найбільше виросли витрати на {top['category']}: {year} до {year - 1}"


def changes_figure(ch: pd.DataFrame, currency: str) -> go.Figure:
    if ch.empty:
        return _empty("Немає витрат для порівняння двох років", 260)
    ch = ch.sort_values("change")
    colors = [T.more if v > 0 else T.less for v in ch["change"]]
    hover = [
        f"<b>{c}</b><br>{fmt.money(p, currency)} -> {fmt.money(n, currency)}<br>"
        f"{_signed_money(v, currency, False)}"
        for c, p, n, v in zip(ch["category"], ch["previous"], ch["current"], ch["change"])
    ]
    fig = go.Figure(
        go.Bar(
            x=ch["change"],
            y=ch["category"],
            orientation="h",
            marker={"color": colors},
            text=[_signed_money(v, currency) for v in ch["change"]],
            textposition="outside",
            cliponaxis=False,
            textfont={"color": T.text_2, "size": 11},
            customdata=hover,
            hovertemplate="%{customdata}<extra></extra>",
        )
    )
    low, high = float(ch["change"].min()), float(ch["change"].max())
    money_axis(fig, low, high, currency, axis="x")
    pad = (high - min(low, 0)) * 0.18
    fig.update_xaxes(range=[min(low, 0) - pad, max(high, 0) + pad], showgrid=True, gridcolor=T.grid)
    fig.update_yaxes(ticks="", automargin=True)
    fig.update_layout(showlegend=False, bargap=0.35)
    return style_figure(fig, height=60 + 30 * len(ch), margin={"l": 10, "r": 10, "t": 10, "b": 10})


# ---------------------------------------------------------------- page


def render(store: dict | None, tx: pd.DataFrame):
    if not store:
        raise PreventUpdate
    f = Filters.from_store(store)
    cur = f.currency
    last_date = pd.Timestamp(store.get("last_date") or tx["date"].max()).normalize()
    first_date = pd.Timestamp(tx["date"].min()).normalize()
    end = min(f.end, last_date)
    # the whole history with the same categories, wallets and one-off switch
    history = cache.rows(tx, None, None, f.categories, f.wallets, f.exclude_one_offs, f.labels)
    expense_only = not (history["kind"] == "income").any() and not history.empty
    rows = f.rows(tx)

    full_end = dyn.last_full_month(last_date)
    partial_month = last_date.replace(day=1) if full_end < last_date.replace(day=1) else None
    cum = dyn.cumulative_net(rows, cur)
    summary = dyn.cumulative_summary(cum)

    roll_all = dyn.rolling_12m(history, cur, last_date)
    # a trend needs room: short periods show the 24 months that end with the period
    trend_start = min(
        f.start.replace(day=1), end.replace(day=1) - pd.DateOffset(months=MIN_TREND_MONTHS - 1)
    )
    roll = roll_all[(roll_all["month"] >= trend_start) & (roll_all["month"] <= end)]

    years = range(f.start.year, max(f.start.year, end.year) + 1)
    yoy = dyn.year_over_year(history, cur, years, last_date, first_date)
    # a single year in the period still gets compared with the one before it
    if len(yoy) == 1:
        yoy = dyn.year_over_year(history, cur, [end.year - 1, end.year], last_date, first_date)
    season = dyn.seasonality(history, cur, years, first_date, last_date)
    change_year = end.year if end.year - 1 >= first_date.year else None
    if change_year is not None and dyn.year_window(change_year - 1, last_date)[0] < first_date:
        change_year = None
    changes = (
        dyn.biggest_changes(history, cur, change_year, last_date, TOP_CHANGES)
        if change_year is not None
        else pd.DataFrame()
    )

    # one short line on top; how the trends pick their months is folded under «Як рахується»
    short = [f"{f.start:%d.%m.%Y} - {end:%d.%m.%Y}"]
    method = []
    if partial_month is not None and end >= partial_month:
        short.append(f"дані по {last_date:%d.%m.%Y}")
        method.append(f"Ковзні 12 місяців - по {month_label(full_end)}, останній повний місяць.")
    method.append(
        "Ковзні 12 місяців і порівняння з минулим роком беруть і місяці до початку періоду."
    )
    if trend_start < f.start.replace(day=1):
        method.append(
            f"Період коротший за {MIN_TREND_MONTHS} міс., тому графіки трендів - з {month_label(trend_start)}."
        )
    if expense_only:
        short.append("у вибірці лише витрати, тому доходи і норма заощаджень не показуються")
    caption = [html.Span(" · ".join(short)), method_details(" ".join(method), "ms-2")]

    cool, warm = "зелений", ("теракотовий" if T.name == "editorial" else "помаранчевий")
    years_note = (
        f"Роки, які перетинає період ({years[0]}-{years[-1]})"
        if len(years) > 1
        else f"Рік {years[0]} (щоб побачити кілька років, вибери довший період)"
    )
    years_note += (
        f". Колір - місяць проти середнього місяця свого року: {cool} - дешевше, {warm} - дорожче. "
        "* - неповний місяць, у середнє не входить. Рік, де менше 6 повних місяців, не фарбується."
    )

    return (
        caption,
        kpi_cards(summary, roll, yoy, cur, expense_only),
        cumulative_title(summary, f.start, cur),
        cumulative_figure(cum, cur, partial_month),
        rolling_title(roll, expense_only),
        rolling_figure(roll, cur, expense_only),
        savings_title(roll) if not expense_only else "Норма заощаджень за 12 місяців",
        savings_figure(roll, expense_only),
        growth_title(roll, expense_only),
        growth_figure(roll, expense_only),
        yoy_title(yoy, expense_only),
        yoy_view(yoy, cur, expense_only),
        seasonality_title(season),
        seasonality_figure(season, cur),
        years_note,
        changes_title(changes, change_year),
        changes_figure(changes, cur),
        (
            f"Категорії витрат: {change_year} до {change_year - 1}, за однаковий проміжок "
            f"{dyn.year_window(change_year, last_date)[0]:%d.%m}-{dyn.year_window(change_year, last_date)[1]:%d.%m}. "
            f"До {TOP_CHANGES} найбільших зростань і зменшень."
            if change_year is not None
            else "Немає двох років даних для порівняння."
        ),
    )


def _panel(title_id: str, body, caption_id: str | None = None, extra=None) -> html.Div:
    children = [html.H6(id=title_id, className="dynamics-chart-title")]
    if caption_id:
        children.append(html.Div(id=caption_id, className="dynamics-caption mb-2"))
    if extra is not None:
        children.append(html.Div(extra, className="dynamics-caption mb-2"))
    children.append(body)
    return html.Div(className="dynamics-panel", children=children)


def _graph(id_: str, height: int = 300) -> dcc.Graph:
    return graph(id_, height)


def layout():
    return html.Div(
        id="dynamics-body",
        children=[
            html.H1("Динаміка", className="page-title"),
            html.Div(id="dynamics-period", className="dynamics-caption mb-3"),
            html.Div(id="dynamics-kpis", className="dynamics-kpis mb-4"),
            _panel(
                "dynamics-cum-title",
                _graph("dynamics-cum", 340),
                extra="Сума (доходи - витрати) наростаючим підсумком з початку періоду. Це не баланс рахунків: "
                "початкових залишків у даних немає. Стовпчики - нетто кожного місяця.",
            ),
            html.Div(
                className="dynamics-row",
                children=[
                    _panel(
                        "dynamics-rolling-title",
                        _graph("dynamics-rolling"),
                        extra="Кожна точка - сума за 12 місяців, що закінчуються цим місяцем. Згладжує сезонність.",
                    ),
                    _panel(
                        "dynamics-savings-title",
                        _graph("dynamics-savings"),
                        extra="(доходи - витрати) / доходи за ті самі 12 місяців.",
                    ),
                ],
            ),
            html.Div(
                className="dynamics-row",
                children=[
                    _panel(
                        "dynamics-growth-title",
                        _graph("dynamics-growth"),
                        extra="12 місяців до тих самих 12 місяців роком раніше. Вище нуля - ростуть.",
                    ),
                    _panel("dynamics-yoy-title", html.Div(id="dynamics-yoy")),
                ],
            ),
            _panel(
                "dynamics-season-title",
                _graph("dynamics-season"),
                caption_id="dynamics-season-note",
            ),
            _panel(
                "dynamics-changes-title",
                _graph("dynamics-changes", 360),
                caption_id="dynamics-changes-note",
            ),
        ],
    )


def register(app, data):
    tx = data.transactions

    @app.callback(
        Output("dynamics-period", "children"),
        Output("dynamics-kpis", "children"),
        Output("dynamics-cum-title", "children"),
        Output("dynamics-cum", "figure"),
        Output("dynamics-rolling-title", "children"),
        Output("dynamics-rolling", "figure"),
        Output("dynamics-savings-title", "children"),
        Output("dynamics-savings", "figure"),
        Output("dynamics-growth-title", "children"),
        Output("dynamics-growth", "figure"),
        Output("dynamics-yoy-title", "children"),
        Output("dynamics-yoy", "children"),
        Output("dynamics-season-title", "children"),
        Output("dynamics-season", "figure"),
        Output("dynamics-season-note", "children"),
        Output("dynamics-changes-title", "children"),
        Output("dynamics-changes", "figure"),
        Output("dynamics-changes-note", "children"),
        Input("filters", "data"),
    )
    @cache.memo
    @themed
    def update(store):
        return render(store, tx)
