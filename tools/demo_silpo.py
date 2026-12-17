"""Invented Silpo receipts for the demo data set (used by ``make_demo_data.py``).

Part of the demo card's grocery purchases in the last ``HISTORY_DAYS`` become purchases at the chain.
Most of them get a receipt with invented products; the rest stay without one, like a purchase
where the loyalty card was not scanned. Product prices follow their own random trends, some
products are on discount, and a few receipts are partly paid with bonuses. The Spendee amount
and the bank line are the receipt total, and the receipt time is a few seconds after the bank time.
"""

from __future__ import annotations

import csv
import math
from datetime import timedelta
from pathlib import Path

CHAIN = "Сільпо"
HISTORY_DAYS = 365  # the loyalty account keeps about a year of receipts
CITIES = [("Місто А", ["вул. Центральна, 1", "просп. Миру, 20"]), ("Місто Б", ["вул. Садова, 5"])]

# name, unit, base price (UAH), category. Generic products, no brands.
CATALOG = [
    ("Банани", "кг", 60, "Овочі й фрукти"),
    ("Яблука", "кг", 35, "Овочі й фрукти"),
    ("Томати", "кг", 90, "Овочі й фрукти"),
    ("Огірки", "кг", 70, "Овочі й фрукти"),
    ("Картопля", "кг", 20, "Овочі й фрукти"),
    ("Морква", "кг", 18, "Овочі й фрукти"),
    ("Авокадо", "шт", 45, "Овочі й фрукти"),
    ("Апельсини", "кг", 65, "Овочі й фрукти"),
    ("Молоко 2,5%", "900мл", 42, "Молочне й яйця"),
    ("Кефір 1%", "900мл", 40, "Молочне й яйця"),
    ("Сир твердий", "кг", 420, "Молочне й яйця"),
    ("Йогурт питний", "300г", 35, "Молочне й яйця"),
    ("Яйця курячі", "10шт", 55, "Молочне й яйця"),
    ("Масло вершкове 82%", "200г", 90, "Молочне й яйця"),
    ("Сметана 15%", "350г", 38, "Молочне й яйця"),
    ("Філе куряче", "кг", 180, "М'ясо й птиця"),
    ("Свинина ошийок", "кг", 260, "М'ясо й птиця"),
    ("Ковбаса варена", "кг", 230, "М'ясо й птиця"),
    ("Форель охолоджена", "кг", 650, "Риба й морепродукти"),
    ("Скумбрія копчена", "кг", 320, "Риба й морепродукти"),
    ("Хліб житній", "шт", 32, "Хліб і випічка"),
    ("Батон нарізний", "шт", 28, "Хліб і випічка"),
    ("Круасан", "шт", 25, "Хліб і випічка"),
    ("Рис довгозернистий", "1кг", 70, "Бакалія й соуси"),
    ("Крупа гречана", "1кг", 55, "Бакалія й соуси"),
    ("Макарони", "500г", 40, "Бакалія й соуси"),
    ("Олія соняшникова", "850мл", 75, "Бакалія й соуси"),
    ("Соус томатний", "300г", 35, "Бакалія й соуси"),
    ("Шоколад молочний", "90г", 45, "Солодке й снеки"),
    ("Печиво вівсяне", "300г", 50, "Солодке й снеки"),
    ("Чипси картопляні", "130г", 60, "Солодке й снеки"),
    ("Морозиво пломбір", "шт", 30, "Солодке й снеки"),
    ("Вода мінеральна", "1,5л", 22, "Напої"),
    ("Сік апельсиновий", "1л", 65, "Напої"),
    ("Чай чорний", "25пак", 55, "Напої"),
    ("Пиво світле", "0,5л", 40, "Алкоголь"),
    ("Вино сухе", "0,75л", 220, "Алкоголь"),
    ("Піца заморожена", "шт", 120, "Готова їжа"),
    ("Пакет", "шт", 3, "Побут і пакети"),
    ("Засіб для посуду", "500мл", 70, "Побут і пакети"),
]
PER_KG = {"кг"}
NAMES = [c[0] for c in CATALOG]


def categories_rows() -> list[tuple[str, str, str]]:
    """Reference rows (category, words, comment): the first words of the catalog's names."""
    words: dict[str, list[str]] = {}
    for name, _, _, cat in CATALOG:
        first = name.split()[0].lower()
        if first not in words.setdefault(cat, []):
            words[cat].append(first)
    return [(cat, " ".join(w), "демо") for cat, w in words.items()]


class Receipts:
    def __init__(self, gen):
        self.gen, self.r = gen, gen.r
        r = self.r
        # Own yearly price change per product: from cheaper to much dearer.
        self.slope = {name: r.gauss(0.08, 0.12) for name, *_ in CATALOG}
        self.weight = {name: r.lognormvariate(0, 0.8) for name, *_ in CATALOG}
        self.receipts: list[dict] = []
        self.items: list[dict] = []

    def price(self, name: str, base: float, when) -> float:
        years = (when.date() - self.gen.start).days / 365.25
        return base * math.exp(self.slope[name] * years) * self.r.uniform(0.95, 1.05)

    def basket(self, target: float, when) -> list[dict]:
        r = self.r
        names = [c[0] for c in CATALOG if c[0] != "Пакет"]
        weights = [self.weight[n] for n in names]
        by_name = {c[0]: c for c in CATALOG}
        lines, total = [], 0.0
        while total < target * 0.97 or not lines:
            name, unit, base, _ = by_name[r.choices(names, weights)[0]]
            qty = round(r.uniform(0.3, 1.8), 3) if unit in PER_KG else r.choice([1, 1, 1, 2, 3])
            full = round(self.price(name, base, when), 2)
            off = r.uniform(0.1, 0.35) if r.random() < 0.3 else 0.0
            price = round(full * (1 - off), 2)
            line = round(qty * price, 2)
            lines.append(dict(name=name, unit=unit, qty=qty, price=price, line=line, full=full))
            total += line
        if r.random() < 0.6:
            lines.append(dict(name="Пакет", unit="шт", qty=1, price=3.0, line=3.0, full=3.0))
        return lines

    def make(self, txs: list) -> None:
        """Turn some grocery card expenses into chain purchases, most of them with a receipt."""
        r, gen = self.r, self.gen
        since = gen.end - timedelta(days=HISTORY_DAYS)
        city, stores = r.choice(CITIES)
        share = r.uniform(0.3, 0.6)
        for n, t in enumerate(txs):
            if t.when.date() < since or r.random() > share:
                continue
            t.shop = CHAIN
            t.bank_when = t.when - timedelta(minutes=r.randint(1, 300))
            if r.random() < 0.15:
                continue  # card not scanned: no receipt
            lines = self.basket(-t.amount, t.when)
            items_sum = round(sum(x["line"] for x in lines), 2)
            used = round(min(items_sum - 1, r.uniform(10, 80)), 2) if r.random() < 0.15 else 0.0
            paid = round(items_sum - used, 2)
            t.amount = -paid
            moment = (t.bank_when + timedelta(seconds=r.randint(4, 15))).replace(tzinfo=None)
            rid = f"demo{n:05d}"
            discount = round(sum(x["qty"] * (x["full"] - x["price"]) for x in lines), 2)
            self.receipts.append(
                dict(
                    receipt_id=rid,
                    datetime=moment.isoformat(timespec="seconds"),
                    city=city,
                    store=r.choice(stores),
                    total_uah=paid,
                    discount_uah=discount,
                    bonuses_earned=round(paid * 0.01, 2) if r.random() < 0.5 else 0,
                    bonuses_used_uah=used,
                    items_count=len(lines),
                    items_sum_uah=items_sum,
                    promos="",
                    receipt_url="",
                )
            )
            for x in lines:
                self.items.append(
                    dict(
                        receipt_id=rid,
                        datetime=moment.isoformat(timespec="seconds"),
                        lager_id=str(1000 + NAMES.index(x["name"])),
                        name=x["name"],
                        unit=x["unit"],
                        quantity=x["qty"],
                        price_uah=x["price"],
                        line_sum_uah=x["line"],
                    )
                )

    def write(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        for name, rows in (("receipts.csv", self.receipts), ("items.csv", self.items)):
            if not rows:
                continue
            with open(folder / name, "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, list(rows[0]))
                w.writeheader()
                w.writerows(rows)
