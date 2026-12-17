"""Invented letters for the demo data set (used by ``make_demo_data.py``): what ``findash.gmail`` reads.

- Train tickets: regular rides between invented towns, paid by card at the railway (MCC 4112) a minute
  or two before the letter. A few letters are for two tickets, one ticket is refunded.
- Event tickets: a few invented concerts and plays with the amount in the letter.
- Fiscal receipts: some card purchases in invented shops and a few paid in cash, with invented products.
- Hotel bookings: one stay per demo trip, plus one cancelled booking.
All names are generic, nothing is taken from real data.
"""

from __future__ import annotations

import csv
import json
from datetime import UTC, date, timedelta
from pathlib import Path

HOME = "Місто А"
# station of departure, train route (its last station is the direction)
RIDES = [
    (HOME, "Місто А — Столиця"),
    ("Столиця", "Столиця — Місто А"),
    (HOME, "Місто А — Місто В"),
    ("Місто В", "Місто В — Місто А"),
]
EVENTS = [
    ("Концерт гурту «Приклад»", "Столиця", "Палац культури"),
    ("Вистава «Вигадана п'єса»", HOME, "Міський театр"),
    ("Стендап «Вечір жартів»", HOME, "Клуб «Сцена»"),
    ("Фестиваль «Літо»", "Місто В", "Парк"),
]
SHOPS = [
    ("Магазин техніки", ["Кабель USB-C", "Зарядний пристрій", "Навушники"], 150, 1500),
    ("Книгарня", ["Роман", "Збірка оповідань", "Блокнот"], 120, 600),
    ("Будівельний гіпермаркет", ["Лампа", "Фарба 1 л", "Щітка", "Шурупи"], 40, 900),
    ("Перукарня", ["Стрижка"], 350, 600),
]
RAIL = "Залізниця"
TICKETS = "Квитки онлайн"


class Letters:
    def __init__(self, gen, tx_class, card: str, cash: str):
        self.gen, self.r, self.Tx, self.card, self.cash = gen, gen.r, tx_class, card, cash
        self.trains: list[dict] = []
        self.events: list[dict] = []
        self.receipts: list[dict] = []
        self.bookings: list[dict] = []
        self.n = 0

    def _id(self) -> str:
        self.n += 1
        return f"demo{self.n:05d}"

    @staticmethod
    def _utc(when) -> str:
        return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _pay(self, when, category: str, amount: float, shop: str, mcc: int | None = None, note=""):
        bank = when - timedelta(minutes=self.r.randint(1, 3))
        tx = self.Tx(when, self.card, "Expense", category, -amount, "UAH", note, [], shop)
        tx.bank_when, tx.mcc = bank, mcc
        self.gen.add(tx)
        return bank

    def make(self) -> None:
        r, gen = self.r, self.gen
        day = gen.start + timedelta(days=r.randint(3, 20))
        refunded = False
        while day < gen.end - timedelta(days=5):
            station, route = r.choice(RIDES)
            several = r.random() < 0.25
            amount = round(r.uniform(250, 700) * (2 if several else 1), 2)
            bought = gen.moment(day)
            bank = self._pay(bought, "Transport", amount, RAIL, 4112, "квиток на потяг")
            depart = bought + timedelta(days=r.randint(0, 10), hours=r.randint(1, 9))
            letter = bank + timedelta(minutes=2)
            ticket = dict(
                id=self._id(),
                email_utc=self._utc(letter),
                kind="buy",
                train=f"{r.randint(1, 199):03d}Д",
                route=route,
                from_station=station,
                departure_local=depart.strftime("%Y-%m-%d %H:%M"),
                tickets="2+" if several else "1",
                note="",
            )
            self.trains.append(ticket)
            if not refunded and r.random() < 0.1:
                refunded = True
                back = round(amount * 0.8, 2)
                when = letter + timedelta(days=1)
                self.trains.append(
                    {
                        **ticket,
                        "id": self._id(),
                        "email_utc": self._utc(when),
                        "kind": "refund",
                        "departure_local": "",
                        "tickets": "",
                        "note": f"повернення +{back}",
                    }
                )
            day += timedelta(days=r.randint(10, 40))

        for title, city, venue in r.sample(EVENTS, k=3):
            day = gen.start + timedelta(days=r.randrange(10, max(11, gen.days - 30)))
            tickets = r.randint(1, 3)
            amount = round(tickets * r.uniform(300, 1200), 2)
            bought = gen.moment(day)
            bank = self._pay(bought, "Entertainment & Chill", amount, TICKETS)
            show = (bought + timedelta(days=r.randint(5, 40))).replace(hour=19, minute=0, second=0)
            self.events.append(
                dict(
                    id=self._id(),
                    email_utc=self._utc(bank + timedelta(minutes=1)),
                    source="квитки онлайн",
                    title=title,
                    city=city,
                    venue=venue,
                    event_time=show.strftime("%Y-%m-%d %H:%M"),
                    tickets=tickets,
                    total_uah=f"{amount:.2f}",
                )
            )

        for _ in range(12):
            shop, goods, low, high = r.choice(SHOPS)
            day = gen.start + timedelta(days=r.randrange(1, gen.days - 1))
            when = gen.moment(day)
            lines = [
                [g, r.choice([1, 1, 2]), round(r.uniform(low, high) / 2)]
                for g in r.sample(goods, k=r.randint(1, len(goods)))
            ]
            total = float(sum(q * p for _, q, p in lines))
            cash = shop == "Перукарня" and r.random() < 0.6
            if cash:
                self.gen.add(self.Tx(when, self.cash, "Expense", "Health & Beauty", -total, "UAH"))
                receipt_at = when
            else:
                category = "Health & Beauty" if shop == "Перукарня" else "Shopping"
                self._pay(when, category, total, shop)
                receipt_at = when - timedelta(minutes=1)
            self.receipts.append(
                dict(
                    id=self._id(),
                    src="checkbox",
                    receipt_local=receipt_at.strftime("%Y-%m-%d %H:%M:%S"),
                    seller=shop,
                    shop=shop,
                    total=total,
                    pay="cash" if cash else "card",
                    items=lines,
                )
            )

        trips = [row for row in gen.label_rows if row.get("type") == "trip"]
        for n, trip in enumerate(trips):
            days = int(trip["days"])
            start = date.fromisoformat(trip["end_date"]) - timedelta(days=days - 1)
            nights = max(1, days - 1)
            self.bookings.append(
                dict(
                    id=self._id(),
                    conf=f"{n + 1:04d}",
                    email_utc=self._utc(gen.moment(start - timedelta(days=20))),
                    property=f"Готель «Затишок {n + 1}»",
                    city=trip["name"].split(",")[0],
                    checkin=start.isoformat(),
                    checkout=(start + timedelta(days=nights)).isoformat(),
                    nights=nights,
                    guests=2,
                    total=round(nights * r.uniform(1200, 2600), 2),
                    cur="UAH",
                    pay="на місці",
                    status="confirmed",
                )
            )
        if self.bookings:
            self.bookings.append({**self.bookings[0], "id": self._id(), "status": "cancelled"})

    def write(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.*"):
            old.unlink()
        for name, rows in (("uz_tickets.csv", self.trains), ("events.csv", self.events)):
            if rows:
                with open(folder / name, "w", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, list(rows[0]))
                    w.writeheader()
                    w.writerows(rows)
        for name, rows in (("receipts.jsonl", self.receipts), ("bookings.jsonl", self.bookings)):
            (folder / name).write_text(
                "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                encoding="utf-8",
            )
