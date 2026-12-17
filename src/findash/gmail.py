"""Purchases from e-mail: fiscal receipts, train tickets, event tickets and hotel bookings.

The files are prepared from the mailbox by Claude and live in ``gmail_dir`` (outside git):

- ``receipts.jsonl`` - one JSON object per line: id, src, receipt_local (Kyiv time "YYYY-MM-DD HH:MM:SS",
  missing for receipts that only have a link), seller, shop, total, pay, items ([[name, quantity, price]]).
  A negative total is a refund.
- ``uz_tickets.csv`` - id, email_utc, kind (buy / refund), train, route ("Ковель — Київ"), from_station,
  departure_local ("YYYY-MM-DD HH:MM" or empty), tickets ("1" or "2+"), note. The letter names the train
  and the station of departure, not the station of arrival.
- ``events.csv`` - id, email_utc, source, title, city, venue, event_time, tickets, total_uah.
- ``bookings.jsonl`` - id, email_utc, property, city, checkin, checkout, nights, guests, total, cur, pay,
  status (confirmed / cancelled).

Linking to money. A receipt or an event is the Mono statement line with the same amount at the closest
time (receipt: within ``RECEIPT_WINDOW``; online shops issue the receipt later, so up to ``ONLINE_BEFORE``
earlier). A train ticket letter has no price, so its line is the closest railway payment (MCC 4112)
within ``TICKET_BEFORE`` before and ``TICKET_AFTER`` after the letter. Each line is used once.
The Spendee transaction is the one the line was matched to (``mono.attach_merchants``). A receipt paid
in cash has no line: it is the Spendee expense with the same amount within ``CASH_WINDOW``.
Bookings are not linked: they are often paid at the property in another amount.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .quality import WARNING, QualityReport
from .rates import lookup_rates

RECEIPT_WINDOW = pd.Timedelta(minutes=15)
ONLINE_BEFORE = pd.Timedelta(days=3)
TICKET_BEFORE = pd.Timedelta(minutes=60)
TICKET_AFTER = pd.Timedelta(minutes=10)
EVENT_AFTER = pd.Timedelta(days=1)
CASH_WINDOW = pd.Timedelta(days=2)
RAILWAY_MCC = 4112
STATION_SUFFIX = r"-(?:Пасажирський|Головн\w*)$|\s+\d+$"


def town(station: str) -> str:
    """Station -> town: "Київ-Пасажирський" -> "Київ", "Запоріжжя 1" -> "Запоріжжя"."""
    return re.sub(STATION_SUFFIX, "", str(station).strip())


@dataclass
class Gmail:
    """Tables from the e-mails; all empty without the files."""

    # receipt_id, time, date, seller, shop, total_uah, pay, items, tx_id
    receipts: pd.DataFrame = field(default_factory=pd.DataFrame)
    # receipt_id, name, quantity, price_uah
    items: pd.DataFrame = field(default_factory=pd.DataFrame)
    # ticket_id, time (letter, Kyiv), departure, date, month, train, route, direction, from_station,
    # several (2+ tickets), refund, amount_uah, amount_usd, tx_id
    trains: pd.DataFrame = field(default_factory=pd.DataFrame)
    # event_id, time, date, source, title, city, venue, event_time, tickets, amount_uah, amount_usd, tx_id
    events: pd.DataFrame = field(default_factory=pd.DataFrame)
    # stay_id, booked, property, city, checkin, checkout, nights, guests, amount_uah, amount_usd, cancelled
    stays: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def empty(self) -> bool:
        return all(t.empty for t in (self.receipts, self.trains, self.events, self.stays))


# ---------- reading ----------


def _kyiv(values: pd.Series, timezone: str) -> pd.Series:
    """UTC text -> naive Kyiv time."""
    return (
        pd.to_datetime(values, utc=True, errors="coerce")
        .dt.tz_convert(timezone)
        .dt.tz_localize(None)
    )


def _jsonl(path: Path, report: QualityReport) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            report.add(WARNING, "gmail_bad_line", f"{path.name}: рядок {n} не прочитано")
    return rows


TICKET_COLUMNS = ["id", "email_utc", "kind", "train", "route", "from_station"]
TICKET_COLUMNS += ["departure_local", "tickets", "note"]
EVENT_COLUMNS = ["id", "email_utc", "source", "title", "city", "venue", "event_time", "tickets"]
EVENT_COLUMNS += ["total_uah"]


def _csv(path: Path, columns: list[str]) -> pd.DataFrame:
    """The file as text columns; a missing file or column gives empty text."""
    raw = pd.read_csv(path, dtype=str) if path.exists() else pd.DataFrame(columns=columns)
    return raw.reindex(columns=columns).astype(object).fillna("")


def read_receipts(folder: Path, report: QualityReport) -> tuple[pd.DataFrame, pd.DataFrame]:
    receipts, items = [], []
    for r in _jsonl(folder / "receipts.jsonl", report):
        if not r.get("receipt_local") or r.get("total") is None:
            continue  # only a link to the receipt, no amount
        receipts.append(
            {
                "receipt_id": str(r["id"]),
                "time": pd.Timestamp(r["receipt_local"]),
                "seller": r.get("seller") or "",
                "shop": r.get("shop") or "",
                "total_uah": float(r["total"]),
                "pay": str(r.get("pay") or ""),
            }
        )
        for item in r.get("items") or []:
            name, qty, price = (list(item) + [None, None, None])[:3]
            items.append(
                {
                    "receipt_id": str(r["id"]),
                    "name": str(name),
                    "quantity": float(qty or 0),
                    "price_uah": float(price or 0),
                }
            )
    rec = pd.DataFrame(
        receipts, columns=["receipt_id", "time", "seller", "shop", "total_uah", "pay"]
    )
    it = pd.DataFrame(items, columns=["receipt_id", "name", "quantity", "price_uah"])
    return rec, it


def read_trains(folder: Path, timezone: str) -> pd.DataFrame:
    path = folder / "uz_tickets.csv"
    raw = _csv(path, TICKET_COLUMNS)
    ends = raw["route"].str.split(r"\s+[\u2014-]\s+", regex=True)
    route = ends.str[0].map(town) + " - " + ends.str[-1].map(town)
    refund_amount = pd.to_numeric(raw["note"].str.extract(r"\+([\d.]+)")[0], errors="coerce")
    return pd.DataFrame(
        {
            "ticket_id": raw["id"],
            "time": _kyiv(raw["email_utc"], timezone),
            "departure": pd.to_datetime(raw["departure_local"], errors="coerce"),
            "train": raw["train"],
            "route": route,
            "direction": ends.str[-1].map(town),
            "from_station": raw["from_station"].map(town),
            "several": raw["tickets"].str.contains(r"\+"),
            "refund": raw["kind"].eq("refund"),
            "refund_uah": refund_amount,
        }
    )


def read_events(folder: Path, timezone: str) -> pd.DataFrame:
    raw = _csv(folder / "events.csv", EVENT_COLUMNS)
    return pd.DataFrame(
        {
            "event_id": raw["id"],
            "time": _kyiv(raw["email_utc"], timezone),
            "source": raw["source"],
            "title": raw["title"],
            "city": raw["city"],
            "venue": raw["venue"],
            "event_time": pd.to_datetime(raw["event_time"], errors="coerce"),
            "tickets": pd.to_numeric(raw["tickets"], errors="coerce"),
            "total_uah": pd.to_numeric(raw["total_uah"], errors="coerce"),
        }
    )


def read_stays(folder: Path, timezone: str, report: QualityReport) -> pd.DataFrame:
    rows = [
        {
            "stay_id": str(b["id"]),
            "booked": b.get("email_utc"),
            "property": b.get("property") or "",
            "city": b.get("city") or "",
            "checkin": b.get("checkin"),
            "checkout": b.get("checkout"),
            "nights": b.get("nights"),
            "guests": b.get("guests"),
            "amount_uah": b.get("total") if (b.get("cur") or "UAH") == "UAH" else None,
            "cancelled": b.get("status") != "confirmed",
        }
        for b in _jsonl(folder / "bookings.jsonl", report)
    ]
    cols = ["stay_id", "booked", "property", "city", "checkin", "checkout", "nights", "guests"]
    st = pd.DataFrame(rows, columns=[*cols, "amount_uah", "cancelled"])
    st["booked"] = _kyiv(st["booked"], timezone)
    for name in ("checkin", "checkout"):
        st[name] = pd.to_datetime(st[name], errors="coerce")
    for name in ("nights", "guests", "amount_uah"):
        st[name] = pd.to_numeric(st[name], errors="coerce")
    return st


# ---------- linking ----------


def _bank(statements: pd.DataFrame, timezone: str) -> pd.DataFrame:
    if statements.empty:
        return pd.DataFrame(columns=["line", "time", "amount", "mcc"])
    return pd.DataFrame(
        {
            "line": statements.index,
            "time": statements["bank_time"].dt.tz_convert(timezone).dt.tz_localize(None),
            "amount": statements["bank_amount"].round(2),
            "mcc": pd.to_numeric(statements["mcc"], errors="coerce"),
        }
    )


def _closest(
    want: pd.DataFrame, bank: pd.DataFrame, before: pd.Timedelta, after: pd.Timedelta, used: set
) -> pd.Series:
    """Bank line for each wanted row (time, key) with the same key, bank time in [time-before, time+after]."""
    out = pd.Series(pd.NA, index=want.index, dtype="Int64")
    if want.empty or bank.empty:
        return out
    pairs = want.rename_axis("w").reset_index().merge(bank, on="key", suffixes=("", "_bank"))
    diff = pairs["time_bank"] - pairs["time"]
    pairs = pairs[(diff >= -before) & (diff <= after)].assign(gap=diff.abs())
    taken = set()
    for row in pairs.sort_values(["gap", "w", "line"]).itertuples():
        if row.w in taken or row.line in used:
            continue
        taken.add(row.w)
        used.add(row.line)
        out.loc[row.w] = row.line
    return out


def _tx_of_lines(lines: pd.Series, tx: pd.DataFrame) -> pd.Series:
    line_tx = {}
    if "bank_line" in tx.columns:
        linked = tx.dropna(subset=["bank_line"])
        line_tx = dict(zip(linked["bank_line"].astype(int), linked["id"]))
    return lines.map(lambda v: line_tx.get(int(v)) if pd.notna(v) else None)


def _cash(
    want: pd.DataFrame, tx: pd.DataFrame, taken: set, window: pd.Timedelta = CASH_WINDOW
) -> pd.Series:
    """Spendee expense with the same amount (UAH) closest to the time, for rows without a bank line."""
    out = pd.Series(None, index=want.index, dtype=object)
    if want.empty or tx.empty:
        return out
    spent = tx[(tx["type"] == "Expense") & (tx["currency"] == "UAH") & ~tx["id"].isin(taken)]
    pool = pd.DataFrame(
        {
            "id": spent["id"],
            "key": (-spent["amount"]).round(2),
            "time_tx": spent["kyiv_time"],
        }
    )
    pairs = want.rename_axis("w").reset_index().merge(pool, on="key")
    if pairs.empty:
        return out
    pairs = pairs.assign(gap=(pairs["time_tx"] - pairs["time"]).abs())
    pairs = pairs[pairs["gap"] <= window].sort_values(["gap", "w"])
    for row in pairs.itertuples():
        if pd.notna(out.loc[row.w]) or row.id in taken:
            continue
        taken.add(row.id)
        out.loc[row.w] = row.id
    return out


def _usd(table: pd.DataFrame, rates: pd.DataFrame, column: str = "time") -> pd.Series:
    if table.empty:
        return pd.Series(dtype=float)
    return (
        table["amount_uah"]
        / lookup_rates(table[column].dt.normalize(), "USD", rates)["rate"].values
    )


# ---------- building ----------


def build_gmail(
    folder: Path | None,
    statements: pd.DataFrame,
    tx: pd.DataFrame,
    rates: pd.DataFrame,
    timezone: str,
    report: QualityReport,
) -> Gmail:
    if folder is None or not Path(folder).is_dir():
        return Gmail()
    folder = Path(folder)
    receipts, items = read_receipts(folder, report)
    trains = read_trains(folder, timezone)
    events = read_events(folder, timezone)
    stays = read_stays(folder, timezone, report)
    if receipts.empty and trains.empty and events.empty and stays.empty:
        return Gmail()

    bank = _bank(statements, timezone)
    used: set = set()
    # UTC of Spendee rows -> naive Kyiv, the same clock as the files
    if not tx.empty:
        utc = pd.to_datetime(tx["timestamp_utc"], utc=True)
        tx = tx.assign(kyiv_time=utc.dt.tz_convert(timezone).dt.tz_localize(None))

    # receipts: same amount close in time; online receipts come a few days after the payment
    spend = bank[bank["amount"] < 0].assign(key=lambda b: -b["amount"])
    want = receipts.assign(key=receipts["total_uah"].round(2))
    paid = want[want["total_uah"] > 0]
    lines = _closest(paid, spend, RECEIPT_WINDOW, RECEIPT_WINDOW, used)
    rest = paid[lines.isna()]
    lines = lines.combine_first(_closest(rest, spend, ONLINE_BEFORE, pd.Timedelta(hours=1), used))
    receipts["tx_id"] = _tx_of_lines(lines.reindex(receipts.index), tx)
    taken = set(receipts["tx_id"].dropna())
    no_line = paid[lines.reindex(paid.index).isna()]
    cash = _cash(no_line, tx, taken)
    receipts["tx_id"] = receipts["tx_id"].combine_first(cash.reindex(receipts.index))
    receipts["date"] = receipts["time"].dt.normalize()
    receipts["items"] = receipts["receipt_id"].map(items.groupby("receipt_id").size()).fillna(0)

    # events: the amount from the letter, paid up to a day after it
    ev = events.assign(key=events["total_uah"].round(2))
    ev_lines = _closest(ev.dropna(subset=["key"]), spend, TICKET_BEFORE, EVENT_AFTER, used)
    events["tx_id"] = _tx_of_lines(ev_lines.reindex(events.index), tx)
    events = events.rename(columns={"total_uah": "amount_uah"})
    events["date"] = events["time"].dt.normalize()
    events["amount_usd"] = _usd(events, rates).values if not events.empty else []

    # train tickets: no price in the letter -> closest railway payment
    rail = spend[spend["mcc"] == RAILWAY_MCC].assign(key=0)
    buys = trains[~trains["refund"]].assign(key=0)
    t_lines = _closest(buys, rail, TICKET_BEFORE, TICKET_AFTER, used)
    by_line = dict(zip(bank["line"], -bank["amount"]))
    trains["amount_uah"] = t_lines.reindex(trains.index).map(
        lambda v: by_line.get(int(v)) if pd.notna(v) else None
    )
    trains.loc[trains["refund"], "amount_uah"] = -trains.loc[trains["refund"], "refund_uah"]
    trains["amount_uah"] = pd.to_numeric(trains["amount_uah"], errors="coerce")
    trains["tx_id"] = _tx_of_lines(t_lines.reindex(trains.index), tx)
    trains = trains.drop(columns="refund_uah")
    trains["date"] = trains["departure"].fillna(trains["time"]).dt.normalize()
    trains["month"] = trains["date"].dt.to_period("M").dt.to_timestamp()
    trains["amount_usd"] = (
        _usd(trains.assign(time=trains["time"]), rates).values if not trains.empty else []
    )

    stays["amount_usd"] = (
        _usd(stays.assign(time=stays["checkin"].fillna(stays["booked"])), rates).values
        if not stays.empty
        else []
    )

    buys_n = int((~trains["refund"]).sum())
    report.stats["Листів-чеків / квитків УЗ / подій / бронювань"] = (
        f"{len(receipts)} / {buys_n} / {len(events)} / {len(stays)}"
    )
    report.stats["Знайдено у Spendee: чеків / квитків / подій"] = (
        f"{receipts['tx_id'].notna().sum()} з {len(receipts)} / "
        f"{trains['tx_id'].notna().sum()} з {buys_n} / {events['tx_id'].notna().sum()} з {len(events)}"
    )
    return Gmail(receipts, items, trains, events, stays)


# ---------- calculations ----------


def details_by_transaction(g: Gmail) -> dict[str, dict]:
    """What the letters say about a Spendee transaction: receipt products and / or the event."""
    out: dict[str, dict] = {}
    if not g.receipts.empty:
        linked = g.receipts.dropna(subset=["tx_id"])
        parts = dict(tuple(g.items.groupby("receipt_id", sort=False)))
        for r in linked.itertuples(index=False):
            if r.receipt_id in parts:
                out.setdefault(r.tx_id, {})["receipt"] = (r.seller, parts[r.receipt_id])
    if not g.events.empty:
        for e in g.events.dropna(subset=["tx_id"]).itertuples(index=False):
            out.setdefault(e.tx_id, {})["event"] = e
    return out


def select_trains(g: Gmail, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    t = g.trains
    if t.empty:
        return t
    return t[(t["date"] >= start) & (t["date"] <= end)]


def train_totals(trains: pd.DataFrame, currency: str) -> dict:
    buys = trains[~trains["refund"]]
    col = f"amount_{currency}"
    spent = trains[col].sum()
    priced = buys[col].notna().sum()
    return {
        "trips": len(buys),
        "several": int(buys["several"].sum()),
        "spent": spent,
        "priced": int(priced),
        "average": buys[col].mean() if priced else float("nan"),
        "refunds": int(trains["refund"].sum()),
        "months": buys["month"].nunique(),
    }


def train_months(trains: pd.DataFrame) -> pd.DataFrame:
    """Departures per month, split by the station of departure."""
    buys = trains[~trains["refund"]]
    if buys.empty:
        return pd.DataFrame(columns=["month", "from_station", "trips"])
    return buys.groupby(["month", "from_station"]).size().rename("trips").reset_index()


def routes(trains: pd.DataFrame, currency: str) -> pd.DataFrame:
    """Station of departure and the train's direction: how often, how much, when last."""
    buys = trains[~trains["refund"]]
    cols = ["from_station", "direction", "trips", "several", "amount", "average", "last"]
    if buys.empty:
        return pd.DataFrame(columns=cols)
    col = f"amount_{currency}"
    t = buys.groupby(["from_station", "direction"]).agg(
        trips=("ticket_id", "size"),
        several=("several", "sum"),
        amount=(col, "sum"),
        average=(col, "mean"),
        last=("date", "max"),
    )
    return t.reset_index().sort_values(["trips", "amount"], ascending=False)[cols]


def select_events(g: Gmail, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    e = g.events
    if e.empty:
        return e
    return e[(e["date"] >= start) & (e["date"] <= end)].sort_values("time", ascending=False)


def select_stays(g: Gmail, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    s = g.stays
    if s.empty:
        return s
    s = s[~s["cancelled"]]
    return s[(s["checkin"] >= start) & (s["checkin"] <= end)].sort_values(
        "checkin", ascending=False
    )


def stays_by_city(stays: pd.DataFrame, currency: str) -> pd.DataFrame:
    cols = ["city", "stays", "nights", "amount", "per_night"]
    if stays.empty:
        return pd.DataFrame(columns=cols)
    col = f"amount_{currency}"
    t = stays.groupby("city").agg(
        stays=("stay_id", "size"), nights=("nights", "sum"), amount=(col, "sum")
    )
    t["per_night"] = t["amount"] / t["nights"].where(t["nights"] > 0)
    return t.reset_index().sort_values("amount", ascending=False)[cols]
