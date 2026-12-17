"""Purchases from e-mails: reading, linking to bank lines and Spendee, page calculations (invented data)."""

import json

import pandas as pd

from findash import gmail as G
from findash.quality import QualityReport

TZ = "Europe/Kyiv"

RECEIPTS = [
    # card, receipt a few seconds after the bank line
    {
        "id": "c1",
        "src": "checkbox",
        "receipt_local": "2026-01-10 18:00:30",
        "seller": "Магазин А",
        "shop": "Вулиця 1",
        "total": 300.0,
        "pay": "card",
        "items": [["Лампа", 2, 100.0], ["Щітка", 1, 100.0]],
    },
    # online shop: the receipt comes two days after the payment
    {
        "id": "c2",
        "src": "checkbox",
        "receipt_local": "2026-01-14 12:00:00",
        "seller": "Інтернет-магазин",
        "shop": "",
        "total": 450.0,
        "pay": "internet",
        "items": [["Книга", 1, 450.0]],
    },
    # cash: no bank line, the Spendee cash expense
    {
        "id": "c3",
        "src": "checkbox",
        "receipt_local": "2026-02-01 15:00:00",
        "seller": "Перукарня",
        "shop": "",
        "total": 400.0,
        "pay": "cash",
        "items": [["Стрижка", 1, 400.0]],
    },
    # refund
    {
        "id": "c4",
        "src": "checkbox",
        "receipt_local": "2026-02-05 15:00:00",
        "seller": "Інтернет-магазин",
        "shop": "",
        "total": -450.0,
        "pay": "refund",
        "items": [["Книга", 1, 450.0]],
    },
    # only a link: skipped
    {"id": "l1", "src": "vchasno", "email_utc": "2026-02-06T10:00:00Z", "total": None},
]
TICKETS = (
    "id,email_utc,kind,train,route,from_station,departure_local,tickets,note\n"
    "u1,2026-01-20T08:02:00Z,buy,001Д,Місто А — Київ-Пасажирський,Місто А,2026-01-25 22:00,2+,\n"
    "u2,2026-02-20T08:02:00Z,buy,002Д,Київ-Пасажирський — Місто А,Київ-Пасажирський,,1,\n"
    "u3,2026-02-22T08:00:00Z,refund,002Д,Київ-Пасажирський — Місто А,,,,повернення +150.50\n"
    "u4,2026-03-01T08:00:00Z,buy,003Д,Запоріжжя 1 — Місто Б,Місто А,2026-03-02 10:00,1,\n"
)
EVENTS = (
    "id,email_utc,source,title,city,venue,event_time,tickets,total_uah\n"
    "e1,2026-01-30T17:00:00Z,квитки,Концерт «Приклад»,Місто А,Клуб,2026-02-14 19:00,2,1200.00\n"
    "e2,2026-02-10T17:00:00Z,квитки,Виставка,,,,,\n"
)
BOOKINGS = [
    {
        "id": "b1",
        "email_utc": "2026-01-02T10:00:00Z",
        "property": "Готель 1",
        "city": "Місто Б",
        "checkin": "2026-01-15",
        "checkout": "2026-01-18",
        "nights": 3,
        "guests": 2,
        "total": 3000,
        "cur": "UAH",
        "status": "confirmed",
    },
    {
        "id": "b2",
        "email_utc": "2026-01-03T10:00:00Z",
        "property": "Готель 2",
        "city": "Місто Б",
        "checkin": "2026-02-15",
        "checkout": "2026-02-16",
        "nights": 1,
        "guests": 2,
        "total": 1200,
        "cur": "UAH",
        "status": "confirmed",
    },
    {
        "id": "b3",
        "email_utc": "2026-01-04T10:00:00Z",
        "property": "Готель 3",
        "city": "Місто В",
        "checkin": "2026-03-01",
        "checkout": "2026-03-03",
        "nights": 2,
        "guests": 1,
        "total": 999,
        "cur": "UAH",
        "status": "cancelled",
    },
]


def _folder(tmp_path, tickets=TICKETS, events=EVENTS):
    folder = tmp_path / "gmail"
    folder.mkdir(parents=True)
    lines = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in RECEIPTS)
    (folder / "receipts.jsonl").write_text(lines + "not json\n", encoding="utf-8")
    (folder / "bookings.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in BOOKINGS), encoding="utf-8"
    )
    if tickets is not None:
        (folder / "uz_tickets.csv").write_text(tickets, encoding="utf-8")
    if events is not None:
        (folder / "events.csv").write_text(events, encoding="utf-8")
    return folder


def _statements():
    rows = [
        ("2026-01-10 18:00:10", -300.00, 5200),  # 0: receipt c1
        ("2026-01-10 18:20:00", -300.00, 5200),  # 1: same amount later
        ("2026-01-12 11:00:00", -450.00, 5942),  # 2: online receipt c2
        ("2026-01-20 10:00:30", -900.00, 4112),  # 3: ticket u1 (letter at 10:02 Kyiv)
        ("2026-01-30 19:00:00", -1200.00, 7922),  # 4: event e1
        ("2026-02-20 10:01:00", -320.00, 4112),  # 5: ticket u2
        ("2026-02-20 10:01:30", -50.00, 5812),  # 6: not the railway
        ("2026-03-01 06:00:00", -400.00, 4112),  # 7: too early for u4
    ]
    st = pd.DataFrame(rows, columns=["bank_time", "bank_amount", "mcc"])
    st["bank_time"] = pd.to_datetime(st["bank_time"]).dt.tz_localize(TZ)
    return st


def _tx():
    utc = pd.to_datetime(
        [
            "2026-01-10 16:05",
            "2026-01-12 09:30",
            "2026-01-20 08:10",
            "2026-01-30 17:10",
            "2026-02-20 08:30",
            "2026-02-01 13:30",
            "2026-02-01 13:40",
        ],
        utc=True,
    )
    return pd.DataFrame(
        {
            "id": ["t1", "t2", "t3", "t4", "t5", "cash", "other"],
            "bank_line": pd.array([0, 2, 3, 4, 5, None, None], dtype="Int64"),
            "timestamp_utc": utc,
            "type": "Expense",
            "currency": "UAH",
            "amount": [-300, -450, -900, -1200, -320, -400, -400],
        }
    )


def _rates():
    days = pd.date_range("2026-01-01", "2026-03-31")
    return pd.DataFrame({"date": days, "currency": "USD", "rate": 40.0})


def _build(tmp_path, **kw):
    report = QualityReport()
    g = G.build_gmail(_folder(tmp_path, **kw), _statements(), _tx(), _rates(), TZ, report)
    return g, report


def test_no_folder_gives_empty_tables(tmp_path):
    report = QualityReport()
    assert G.build_gmail(None, _statements(), _tx(), _rates(), TZ, report).empty
    assert G.build_gmail(tmp_path / "missing", _statements(), _tx(), _rates(), TZ, report).empty
    (tmp_path / "empty").mkdir()
    assert G.build_gmail(tmp_path / "empty", _statements(), _tx(), _rates(), TZ, report).empty


def test_receipts_link_by_amount_and_time(tmp_path):
    g, report = _build(tmp_path)
    tx_of = dict(zip(g.receipts["receipt_id"], g.receipts["tx_id"]))
    assert tx_of["c1"] == "t1"  # the closest line, not the later one with the same amount
    assert tx_of["c2"] == "t2"  # online: paid two days before the receipt
    assert tx_of["c3"] in {"cash", "other"}  # cash: the Spendee expense with the same amount
    assert pd.isna(tx_of["c4"])  # refund is not linked
    assert "l1" not in tx_of  # a link without an amount is skipped
    assert any(i.code == "gmail_bad_line" for i in report.issues)
    assert g.receipts.set_index("receipt_id").loc["c1", "items"] == 2


def test_train_tickets_take_the_railway_payment(tmp_path):
    g, _ = _build(tmp_path)
    t = g.trains.set_index("ticket_id")
    assert t.loc["u1", "amount_uah"] == 900 and t.loc["u1", "tx_id"] == "t3"
    assert t.loc["u2", "amount_uah"] == 320  # the railway line, not the other payment
    assert pd.isna(t.loc["u4", "amount_uah"])  # no railway payment close to the letter
    assert t.loc["u3", "refund"] and t.loc["u3", "amount_uah"] == -150.50
    assert t.loc["u1", "from_station"] == "Місто А" and t.loc["u1", "direction"] == "Київ"
    assert t.loc["u2", "from_station"] == "Київ"
    assert t.loc["u4", "route"] == "Запоріжжя - Місто Б"
    assert t.loc["u1", "several"] and not t.loc["u2", "several"]
    assert t.loc["u1", "date"] == pd.Timestamp("2026-01-25")  # by departure
    assert t.loc["u2", "date"] == pd.Timestamp("2026-02-20")  # no departure: the letter's day
    assert abs(t.loc["u1", "amount_usd"] - 22.5) < 1e-9


def test_events_and_details(tmp_path):
    g, _ = _build(tmp_path)
    e = g.events.set_index("event_id")
    assert e.loc["e1", "tx_id"] == "t4" and e.loc["e1", "amount_uah"] == 1200
    assert pd.isna(e.loc["e2", "tx_id"])  # no amount in the letter
    details = G.details_by_transaction(g)
    assert details["t4"]["event"].title == "Концерт «Приклад»"
    seller, items = details["t1"]["receipt"]
    assert seller == "Магазин А" and list(items["name"]) == ["Лампа", "Щітка"]


def test_stays_by_city_skip_cancelled(tmp_path):
    g, _ = _build(tmp_path)
    stays = G.select_stays(g, pd.Timestamp("2026-01-01"), pd.Timestamp("2026-12-31"))
    assert set(stays["stay_id"]) == {"b1", "b2"}
    city = G.stays_by_city(stays, "uah").set_index("city")
    assert city.loc["Місто Б", "nights"] == 4 and city.loc["Місто Б", "amount"] == 4200
    assert city.loc["Місто Б", "per_night"] == 1050
    assert G.stays_by_city(stays.iloc[0:0], "uah").empty


def test_train_calculations(tmp_path):
    g, _ = _build(tmp_path)
    trains = G.select_trains(g, pd.Timestamp("2026-01-01"), pd.Timestamp("2026-03-31"))
    t = G.train_totals(trains, "uah")
    assert t["trips"] == 3 and t["several"] == 1 and t["refunds"] == 1 and t["priced"] == 2
    assert t["spent"] == 900 + 320 - 150.50 and t["average"] == 610
    months = G.train_months(trains)
    assert months["trips"].sum() == 3
    r = G.routes(trains, "uah")
    assert r.iloc[0]["trips"] == 1 and set(r["direction"]) == {"Київ", "Місто А", "Місто Б"}
    empty = trains.iloc[0:0]
    assert G.routes(empty, "uah").empty and G.train_months(empty).empty


def test_missing_ticket_and_event_files(tmp_path):
    g, _ = _build(tmp_path, tickets=None, events=None)
    assert g.trains.empty and g.events.empty and not g.empty
    assert G.select_trains(g, pd.Timestamp("2026-01-01"), pd.Timestamp("2026-12-31")).empty
    assert G.select_events(g, pd.Timestamp("2026-01-01"), pd.Timestamp("2026-12-31")).empty
    assert G.train_totals(g.trains, "uah")["trips"] == 0


def test_town_drops_station_suffix():
    assert G.town("Київ-Пасажирський") == "Київ"
    assert G.town("Одеса-Головна") == "Одеса"
    assert G.town("Запоріжжя 1") == "Запоріжжя"
    assert G.town("Івано-Франківськ") == "Івано-Франківськ"
