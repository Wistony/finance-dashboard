"""Generate a random demo data set for showing the dashboard to other people.

Everything is invented: wallets, amounts, shops, people, labels, trips and even the
exchange rates (a random walk, not NBU history). Every run without ``--seed`` gives
new random trends: each category gets its own random level, growth or decline,
seasonality and sudden jumps, so nothing follows the owner's real data.

    python tools/make_demo_data.py                # new random set in demo/
    python tools/make_demo_data.py --seed 7       # the same set again
    python tools/make_demo_data.py --issues       # plus typical data problems the dashboard warns about
    $env:FINDASH_CONFIG = "demo/config.yaml"; $env:FINDASH_PORT = "8051"
    python -m findash.dashboard

Output (``--out``, default ``demo/``, ignored by git): Spendee exports (one CSV per
wallet), a rates file in NBU format, Mono card statements, reference files
(wallets, labels, one-off expenses, label rules, merchant aliases, product categories),
Silpo receipts (``demo_silpo.py``), letters with receipts, tickets and bookings
(``demo_gmail.py``) and config.yaml.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import math
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from demo_gmail import Letters
from demo_silpo import Receipts, categories_rows

KYIV = ZoneInfo("Europe/Kyiv")
REPO_ROOT = Path(__file__).resolve().parents[1]
# Marks the settings file as invented data; the hosted demo (findash.hosting) refuses any other.
DEMO_MARKER = "demo: true"
AUTHOR = "Demo User"

CARD, CASH, SAVINGS, FX, LOANS = "Mono", "Cash", "Savings", "Mono - FX", "Loans"

# category: (share of monthly spending, payments per month, cash share, subcategory labels, shops)
CATEGORIES = {
    "Food & Drink": (
        0.22,
        24,
        0.15,
        ["Groceries", "Bakery", "Market"],
        ["Маркет Колосок", "FreshBox", "Пекарня Тепло", "Овочева лавка", "Супермаркет Вечір"],
    ),
    "Restaurant": (
        0.10,
        15,
        0.2,
        ["Coffee", "Lunch", "Delivery"],
        ["Кав'ярня Зерно", "Bistro Mosaic", "Піца Сонце", "Coffee Point", "FoodRun Delivery"],
    ),
    "Transport": (
        0.06,
        10,
        0.25,
        ["Taxi", "Metro", "Fuel"],
        ["CityRide", "Метро", "АЗС Струмінь", "GoCab"],
    ),
    "Utilities & Rent": (
        0.20,
        1,
        0.0,
        ["Rent", "Internet"],
        ["Комунальний центр", "NetLine Internet"],
    ),
    "Health & Beauty": (
        0.05,
        2,
        0.1,
        ["Pharmacy", "Dentist", "Barber"],
        ["Аптека Здоров'я", "Dental Studio", "Barber Hub"],
    ),
    "Services": (0.03, 1, 0.0, [], ["Сервіс Майстер"]),
    "Entertainment & Chill": (
        0.04,
        3,
        0.2,
        ["Cinema", "Games"],
        ["Кіно Арка", "GameVault", "Боулінг Страйк"],
    ),
    "Shopping": (
        0.07,
        2,
        0.05,
        ["Clothes", "Electronics"],
        ["Модний Двір", "TechPoint", "UrbanWear"],
    ),
    "Home": (0.04, 2, 0.05, ["Household"], ["Дім і Сад", "HomeMax"]),
    "Sport & Hobbies": (0.03, 2, 0.1, ["Gym"], ["FitLab", "Спорттовари Олімп"]),
    "Books": (0.01, 1, 0.1, [], ["Книгарня Сторінка"]),
    "Education": (0.03, 1, 0.0, ["Courses"], ["SkillUp Academy"]),
    "Gifts": (0.04, 1, 0.3, [], ["Квіти Флора", "Подарунки Лис"]),
    "Family": (0.03, 1, 0.3, [], []),
    "Charity": (0.02, 2, 0.0, [], ["Фонд Добра Справа", "Фонд Світло"]),
    "Travel": (0.02, 1, 0.0, [], ["AirTickets", "Готель Хвиля"]),
    "Car": (0.02, 1, 0.0, ["Car service"], ["СТО Мотор"]),
    "Other": (0.01, 1, 0.3, [], ["Різне"]),
}
LABEL_NAMES = {
    "Groceries": "Продукти",
    "Bakery": "Випічка",
    "Market": "Ринок",
    "Coffee": "Кава",
    "Lunch": "Обіди",
    "Delivery": "Доставка їжі",
    "Taxi": "Таксі",
    "Metro": "Метро",
    "Fuel": "Пальне",
    "Rent": "Оренда",
    "Internet": "Інтернет",
    "Pharmacy": "Аптека",
    "Dentist": "Стоматолог",
    "Barber": "Барбер",
    "Cinema": "Кіно",
    "Games": "Ігри",
    "Clothes": "Одяг",
    "Electronics": "Техніка",
    "Household": "Побут",
    "Gym": "Спортзал",
    "Courses": "Курси",
    "Car service": "Обслуговування авто",
}
# label, name, shop, monthly price in UAH
SUBSCRIPTIONS = [
    ("StreamFlix", "Відеосервіс StreamFlix", "StreamFlix", 250),
    ("TuneBox", "Музика TuneBox", "TuneBox Music", 120),
    ("CloudKeep", "Хмара CloudKeep", "CloudKeep", 90),
    ("NewsDaily", "Новини NewsDaily", "NewsDaily", 150),
    ("FitLab pass", "Абонемент FitLab", "FitLab", 900),
    ("PhonePlan", "Мобільний зв'язок", "Мобільний оператор Хвиля", 250),
]
BUNDLE = (
    "MediaPack",
    "Пакет MediaPack (відео + музика)",
    "MediaPack",
    330,
    ["StreamFlix", "TuneBox"],
)
PEOPLE = ["Андрій К.", "Ірина С.", "Тарас Б.", "Олена В.", "Марко Д.", "Софія Л."]
TRIPS = ["Гори", "Море", "Рим", "Краків", "Озера", "Відень", "Карпатський похід", "Одеса"]
EVENTS = ["Концерт", "Фестиваль", "Конференція", "Весілля друзів"]
NOTES = [
    "",
    "",
    "",
    "",
    "",
    "на вихідних",
    "з друзями",
    "акція",
    "для дому",
    "подарунок",
    "терміново",
]
# Spendee category -> Mono MCC (rough, for the statement only)
MCC = {
    "Food & Drink": 5411,
    "Restaurant": 5812,
    "Transport": 4121,
    "Utilities & Rent": 4900,
    "Health & Beauty": 5912,
    "Services": 4899,
    "Entertainment & Chill": 7832,
    "Shopping": 5651,
    "Home": 5200,
    "Sport & Hobbies": 7997,
    "Books": 5942,
    "Education": 8299,
    "Gifts": 5992,
    "Family": 4829,
    "Charity": 8398,
    "Travel": 4511,
    "Car": 7538,
    "Other": 5999,
}


@dataclass
class Tx:
    when: datetime  # Kyiv time
    wallet: str
    type: str
    category: str
    amount: float  # signed, wallet currency
    currency: str
    note: str = ""
    labels: list[str] = field(default_factory=list)
    shop: str | None = None  # merchant for the Mono statement
    everyday: bool = False  # ordinary spending that balance() may scale
    bank_when: datetime | None = None  # bank time, when it must be known before writing statements
    raw_date: str | None = (
        None  # broken date text written instead of ``when`` (demo of a data error)
    )
    mcc: int | None = None  # MCC for the Mono statement; None = by category


class Generator:
    def __init__(self, seed: int, start: date, end: date):
        self.r = random.Random(seed)
        self.start, self.end = start, end
        self.days = (end - start).days + 1
        self.tx: list[Tx] = []
        self.label_rows: list[dict] = []
        self.one_offs: list[dict] = []
        self.make_rates()
        self.fx_currency = self.r.choice(["USD", "EUR"])
        self.missing_rate_days: set[date] = set()

    # ---------- random helpers ----------
    def t(self, day: date) -> float:
        """Position of a day in the period, 0..1."""
        return (day - self.start).days / max(self.days - 1, 1)

    def trend(self) -> callable:
        """A random path over the period: growth or decline, seasonality and a sudden jump."""
        r = self.r
        slope = r.gauss(0, 0.45)
        amp, phase = r.uniform(0, 0.3), r.uniform(0, 12)
        jump_at, jump = r.random(), (r.uniform(0.5, 1.8) if r.random() < 0.5 else 1.0)

        def f(day: date) -> float:
            season = 1 + amp * math.sin(2 * math.pi * (day.month + phase) / 12)
            return (
                math.exp(slope * self.t(day)) * season * (jump if self.t(day) >= jump_at else 1.0)
            )

        return f

    def moment(self, day: date) -> datetime:
        hour = min(23, max(7, int(self.r.gauss(15, 4))))
        return datetime(
            day.year,
            day.month,
            day.day,
            hour,
            self.r.randrange(60),
            self.r.randrange(60),
            tzinfo=KYIV,
        )

    def months(self):
        d = date(self.start.year, self.start.month, 1)
        while d <= self.end:
            yield d
            d = date(d.year + d.month // 12, d.month % 12 + 1, 1)

    def day_in(self, month: date, lo: int = 1, hi: int = 28) -> date | None:
        d = month.replace(day=self.r.randint(lo, hi))
        return d if self.start <= d <= self.end else None

    # ---------- exchange rates: random walk ----------
    def make_rates(self) -> None:
        r = self.r
        usd, ratio = r.uniform(26, 42), r.uniform(1.03, 1.15)
        drift = r.gauss(0.00012, 0.00015)
        self.rates: dict[date, dict[str, float]] = {}
        day = self.start - timedelta(days=5)
        while day <= self.end + timedelta(days=5):
            usd *= 1 + drift + r.gauss(0, 0.003) + (r.gauss(0, 0.05) if r.random() < 0.0015 else 0)
            usd = max(usd, 10)
            ratio = min(1.25, max(0.95, ratio + r.gauss(0, 0.002)))
            self.rates[day] = {"USD": round(usd, 4), "EUR": round(usd * ratio, 4)}
            day += timedelta(days=1)

    def to_uah(self, amount: float, cur: str, day: date) -> float:
        return amount if cur == "UAH" else amount * self.rates[day][cur]

    # ---------- money in ----------
    def income(self) -> None:
        r = self.r
        # UAH equivalent at the start: a modest or a large income, never the owner's range.
        salary = r.uniform(18_000, 45_000) if r.random() < 0.5 else r.uniform(180_000, 450_000)
        self.monthly_income = salary
        raises = sorted(r.sample(range(3, 60), k=r.randint(1, 4)))
        drop = r.randrange(12, 50) if r.random() < 0.35 else None
        for n, month in enumerate(self.months()):
            if n in raises:
                salary *= r.uniform(1.08, 1.35)
            if drop is not None and n == drop:
                salary *= r.uniform(0.6, 0.85)
            pay_day = self.day_in(month, 3, 8)
            if not pay_day:
                continue
            amount = round(
                salary * r.uniform(0.97, 1.03) / self.rates[pay_day][self.fx_currency], 2
            )
            when = self.moment(pay_day)
            self.add(
                Tx(when, FX, "Income", "Salary", amount, self.fx_currency, labels=["Employer"])
            )
            self.exchange(when + timedelta(hours=2), amount * r.uniform(0.75, 0.95))
            if r.random() < 0.25:  # side job
                d = self.day_in(month, 10, 27)
                if d:
                    self.add(
                        Tx(
                            self.moment(d),
                            CARD,
                            "Income",
                            "Other",
                            round(salary * r.uniform(0.05, 0.3), -1),
                            "UAH",
                            "фриланс",
                            ["Freelance"],
                        )
                    )
            if r.random() < 0.08:
                d = self.day_in(month)
                if d:
                    self.add(
                        Tx(
                            self.moment(d),
                            CARD,
                            "Income",
                            "Gifts",
                            round(r.uniform(500, 5000), -2),
                            "UAH",
                            "подарунок",
                        )
                    )
            if month.month % 3 == 0:  # cashback withdrawal, recorded in Spendee as income
                d = self.day_in(month, 20, 28)
                if d:
                    self.add(
                        Tx(
                            self.moment(d),
                            CARD,
                            "Income",
                            "Other",
                            round(r.uniform(150, 900), 2),
                            "UAH",
                            "кешбек",
                            shop="Виведення кешбеку",
                        )
                    )

    def exchange(self, when: datetime, amount: float) -> None:
        """Sell foreign currency from the FX card to the UAH card (own transfer)."""
        uah = round(amount * self.rates[when.date()][self.fx_currency] * 0.99, 2)
        self.transfer(when, FX, round(amount, 2), self.fx_currency, CARD, uah, "UAH")

    def transfer(self, when, src, amount, cur, dst, amount_in, cur_in, note="") -> None:
        self.add(Tx(when, src, "Outgoing Transfer", "", -amount, cur, note))
        self.add(
            Tx(
                when + timedelta(minutes=self.r.randint(0, 3)),
                dst,
                "Incoming Transfer",
                "",
                amount_in,
                cur_in,
                note,
            )
        )

    # ---------- money out ----------
    def expenses(self) -> None:
        r = self.r
        budget = self.monthly_income * r.uniform(0.7, 1.05)
        core = {"Food & Drink", "Restaurant", "Transport", "Utilities & Rent", "Shopping"}
        for cat, (share, per_month, cash_share, subs, shops) in CATEGORIES.items():
            if cat not in core and r.random() < 0.35:
                continue  # this person simply does not spend on it
            level = budget * share * r.lognormvariate(0, 0.6)  # own proportions of categories
            per_month = max(1, round(per_month * r.uniform(0.5, 1.8)))
            freq, check = (
                self.trend(),
                self.trend(),
            )  # how often and how much per payment, separately
            persistent = cat in ("Utilities & Rent",)
            for month in self.months():
                mid = month.replace(day=15)
                n = per_month if persistent else self.poisson(per_month * freq(mid))
                for _ in range(n):
                    d = self.day_in(month, 1, 10) if persistent else self.day_in(month, 1, 28)
                    if not d:
                        continue
                    amount = level / per_month * check(d) * r.lognormvariate(0, 0.45)
                    amount = max(15, round(amount, 0 if amount > 100 else 1))
                    cash = r.random() < cash_share
                    labels = [r.choice(subs)] if subs and r.random() < 0.55 else []
                    shop = r.choice(shops) if shops else r.choice(PEOPLE)
                    if cat == "Family":
                        labels = [r.choice(["Mom", "Brother"])]
                    if cat == "Gifts" and r.random() < 0.5:
                        shop = r.choice(PEOPLE)
                    self.add(
                        Tx(
                            self.moment(d),
                            CASH if cash else CARD,
                            "Expense",
                            cat,
                            -amount,
                            "UAH",
                            r.choice(NOTES),
                            labels,
                            None if cash else shop,
                            everyday=True,
                        )
                    )

    def poisson(self, lam: float) -> int:
        lam = max(lam, 0)
        n, p, limit = 0, 1.0, math.exp(-lam)
        while True:
            p *= self.r.random()
            if p <= limit:
                return n
            n += 1

    def subscriptions(self) -> None:
        r = self.r
        months = list(self.months())
        chosen = r.sample(SUBSCRIPTIONS, k=r.randint(3, 5))
        for label, name, shop, price in chosen:
            first = r.randrange(0, len(months) // 2)
            last = r.randrange(first + 6, len(months) + 8)
            price *= r.uniform(0.8, 1.3)
            day = r.randint(1, 25)
            for n, month in enumerate(months[first:last], start=first):
                if n and n % 12 == 0 and r.random() < 0.4:
                    price *= r.uniform(1.05, 1.25)
                d = self.day_in(month, day, day)
                if d:
                    self.add(
                        Tx(
                            self.moment(d),
                            CARD,
                            "Expense",
                            "Services",
                            -round(price),
                            "UAH",
                            labels=[label],
                            shop=shop,
                        )
                    )
            self.label_rows.append(dict(label=label, type="subscription", name=name))
        # A bundle that already includes services; it overlaps with them for a while.
        label, name, shop, price, includes = BUNDLE
        start = r.randrange(len(months) // 2, len(months) - 3)
        for month in months[start:]:
            d = self.day_in(month, 12, 12)
            if d:
                self.add(
                    Tx(
                        self.moment(d),
                        CARD,
                        "Expense",
                        "Services",
                        -round(price),
                        "UAH",
                        labels=[label],
                        shop=shop,
                    )
                )
        self.label_rows.append(
            dict(label=label, type="subscription", name=name, includes=",".join(includes))
        )
        for inc in includes:
            if inc not in [c[0] for c in chosen]:
                self.label_rows.append(
                    dict(
                        label=inc,
                        type="subscription",
                        name=next(s[1] for s in SUBSCRIPTIONS if s[0] == inc),
                    )
                )
                for month in months[max(0, start - 10) :]:
                    d = self.day_in(month, 20, 20)
                    if d:
                        p = next(s[3] for s in SUBSCRIPTIONS if s[0] == inc)
                        self.add(
                            Tx(
                                self.moment(d),
                                CARD,
                                "Expense",
                                "Services",
                                -p,
                                "UAH",
                                labels=[inc],
                                shop=next(s[2] for s in SUBSCRIPTIONS if s[0] == inc),
                            )
                        )

    def trips_and_events(self) -> None:
        r = self.r
        for name in r.sample(TRIPS, k=r.randint(3, 5)):
            begin = self.start + timedelta(days=r.randrange(30, self.days - 20))
            days = r.randint(3, 10)
            year = begin.year
            label = f"{name} {year}".replace(" ", "")
            title = f"{name}, {begin:%m.%Y}"
            budget = self.monthly_income * r.uniform(0.15, 0.8)
            pre = begin - timedelta(days=r.randint(20, 60))
            if pre < self.start:
                pre = begin
            else:  # tickets and hotel paid in advance
                self.add(
                    Tx(
                        self.moment(pre),
                        CARD,
                        "Expense",
                        "Travel",
                        -round(budget * 0.45),
                        "UAH",
                        "квитки",
                        [label],
                        "AirTickets",
                    )
                )
            for i in range(days):
                d = begin + timedelta(days=i)
                if d > self.end:
                    break
                for cat in r.sample(
                    ["Restaurant", "Transport", "Entertainment & Chill", "Food & Drink"], k=2
                ):
                    self.add(
                        Tx(
                            self.moment(d),
                            CARD,
                            "Expense",
                            cat,
                            -round(budget * 0.55 / days / 2 * r.uniform(0.5, 1.5)),
                            "UAH",
                            labels=[label],
                            shop=r.choice(CATEGORIES[cat][4]),
                        )
                    )
            self.label_rows.append(
                dict(
                    label=label,
                    type="trip",
                    name=title,
                    start_date=pre.isoformat(),
                    end_date=(begin + timedelta(days=days - 1)).isoformat(),
                    days=days,
                )
            )
        for name in r.sample(EVENTS, k=2):
            d = self.start + timedelta(days=r.randrange(10, self.days - 1))
            label = name.replace(" ", "") + str(d.year)
            for _ in range(r.randint(2, 5)):
                self.add(
                    Tx(
                        self.moment(d),
                        CARD,
                        "Expense",
                        r.choice(["Entertainment & Chill", "Gifts", "Restaurant"]),
                        -round(self.monthly_income * r.uniform(0.005, 0.05)),
                        "UAH",
                        labels=[label],
                        shop="Квиткова каса",
                    )
                )
            self.label_rows.append(
                dict(
                    label=label,
                    type="event",
                    name=f"{name}, {d:%m.%Y}",
                    start_date=d.isoformat(),
                    end_date=d.isoformat(),
                    days=1,
                )
            )

    def big_purchases(self) -> None:
        """Rare large expenses, listed as one-offs for the dashboard toggle."""
        r = self.r
        items = [
            ("Новий ноутбук", "Shopping", "TechPoint"),
            ("Ремонт кухні", "Home", "HomeMax"),
            ("Курс англійської на рік", "Education", "SkillUp Academy"),
            ("Пральна машина", "Home", "Дім і Сад"),
        ]
        for name, cat, shop in r.sample(items, k=r.randint(2, 3)):
            d = self.start + timedelta(days=r.randrange(30, self.days - 1))
            amount = round(self.monthly_income * r.uniform(0.4, 1.2), -2)
            self.add(
                Tx(self.moment(d), CARD, "Expense", cat, -amount, "UAH", name.lower(), shop=shop)
            )
            self.one_offs.append(
                dict(name=name, date=d.isoformat(), wallet=CARD, category=cat, amount=-amount)
            )

    def own_transfers(self) -> None:
        r = self.r
        for month in self.months():
            for _ in range(r.randint(1, 3)):  # cash from ATM
                d = self.day_in(month)
                if d:
                    amt = max(100, round(self.monthly_income * r.uniform(0.02, 0.06), -2))
                    self.transfer(self.moment(d), CARD, amt, "UAH", CASH, amt, "UAH", "банкомат")
            if r.random() < 0.6:  # buy dollars for savings
                d = self.day_in(month, 8, 15)
                if d:
                    uah = round(self.monthly_income * r.uniform(0.05, 0.25), -2)
                    usd = round(uah / self.rates[d]["USD"] / 1.01, 2)
                    self.transfer(
                        self.moment(d), CARD, uah, "UAH", SAVINGS, usd, "USD", "заощадження"
                    )
        for _ in range(2):  # loans to friends and their return
            d = self.start + timedelta(days=r.randrange(30, self.days - 120))
            amt = round(r.uniform(3000, 15000), -2)
            back = d + timedelta(days=r.randint(20, 100))
            self.transfer(self.moment(d), CARD, amt, "UAH", LOANS, amt, "UAH", r.choice(PEOPLE))
            if back <= self.end:
                self.transfer(
                    self.moment(back), LOANS, amt, "UAH", CARD, amt, "UAH", "повернення боргу"
                )

    def inject_issues(self) -> None:
        """Typical problems of real exports, so the dashboard shows its data warnings in a demo."""
        r = self.r
        expenses = [t for t in self.tx if t.type == "Expense" and t.wallet == CARD]
        # Days without an exchange rate: the nearest day's rate is used and the dates are listed.
        self.missing_rate_days = {t.when.date() for t in r.sample(expenses, 3)}
        # A label that is not in the dictionary.
        for t in r.sample(expenses, 4):
            t.labels = t.labels + ["Unsorted"]
        # Spaces around commas between labels and after a category name (trimmed automatically).
        for t in r.sample([t for t in expenses if t.labels], 3):
            t.labels = [t.labels[0] + " ", " Weekend"] if len(t.labels) == 1 else t.labels
        for t in r.sample(expenses, 2):
            t.category += " "
        # Expenses without a category: counted as "Без категорії".
        for t in r.sample([t for t in self.tx if t.type == "Expense" and t.wallet == CASH], 2):
            t.category = ""
        # A transfer whose other half was never recorded.
        d = self.start + timedelta(days=r.randrange(30, self.days - 1))
        self.tx.append(
            Tx(
                self.moment(d),
                CARD,
                "Outgoing Transfer",
                "",
                -round(r.uniform(500, 3000), -2),
                "UAH",
                "переказ на інший рахунок",
            )
        )
        # Errors (not just warnings): a currency missing from the rates file, so the amount
        # cannot be converted, and a row whose date cannot be read, so it is left out.
        d = self.start + timedelta(days=r.randrange(30, self.days - 1))
        self.tx.append(
            Tx(
                self.moment(d),
                CASH,
                "Expense",
                "Travel",
                -round(r.uniform(50, 400)),
                "PLN",
                "обмінник у поїздці",
            )
        )
        broken = r.choice([t for t in self.tx if t.type == "Expense" and t.wallet == CASH])
        broken.raw_date = broken.when.strftime("%d/%m/%Y %H:%M")
        # A one-off rule that no transaction matches.
        self.one_offs.append(
            dict(
                name="Відпустка (дату введено з помилкою)",
                date=self.end.replace(day=1).isoformat(),
                wallet=CARD,
                category="Travel",
                amount=-99999,
            )
        )
        self.tx.sort(key=lambda t: t.when)

    def add(self, tx: Tx) -> None:
        if self.start <= tx.when.date() <= self.end:
            self.tx.append(tx)

    def build(self) -> None:
        self.income()
        self.expenses()
        self.subscriptions()
        self.trips_and_events()
        self.big_purchases()
        self.own_transfers()
        self.tx.sort(key=lambda t: t.when)
        self.balance()
        self.silpo = Receipts(self)
        self.silpo.make(
            [
                t
                for t in self.tx
                if t.wallet == CARD and t.type == "Expense" and t.category == "Food & Drink"
            ]
        )
        self.letters = Letters(self, Tx, CARD, CASH)
        self.letters.make()
        self.tx.sort(key=lambda t: t.when)

    def balance(self) -> None:
        """Keep spending believable next to income: random trends stay, but over any half-year
        everyday spending does not run far above income, so many months end in plus."""
        r = self.r
        months = list(self.months())

        def key(t):
            return date(t.when.year, t.when.month, 1)

        income = {m: 0.0 for m in months}
        spent = {m: 0.0 for m in months}
        for t in self.tx:
            if t.type == "Income":
                income[key(t)] += self.to_uah(t.amount, t.currency, t.when.date())
            elif t.type == "Expense":
                spent[key(t)] += -t.amount
        # Overall level: spending is a random share of income.
        target = r.uniform(0.72, 0.93)
        overall = sum(spent.values()) / max(sum(income.values()), 1)
        cap = r.uniform(0.8, 0.95)  # spending over a half-year stays below income
        scale = {}
        for n, m in enumerate(months):
            window = months[max(0, n - 5) : n + 1]
            inc = sum(income[w] for w in window)
            out = sum(spent[w] for w in window) * target / overall
            scale[m] = target / overall * min(1.0, cap * inc / out if out else 1.0)
        for t in self.tx:
            if t.everyday:
                t.amount = -max(15, round(-t.amount * scale[key(t)], 0 if -t.amount > 100 else 1))

    # ---------- writing ----------
    def write(self, out: Path) -> None:
        for sub in ("spendee", "mono-statements", "reference", "silpo", "gmail"):
            (out / sub).mkdir(parents=True, exist_ok=True)
            for old in (out / sub).glob("*.*"):
                old.unlink()
        currency = {CARD: "UAH", CASH: "UAH", SAVINGS: "USD", FX: self.fx_currency, LOANS: "UAH"}
        for wallet in currency:
            rows = [t for t in self.tx if t.wallet == wallet]
            with open(
                out / "spendee" / f"{wallet.lower().replace(' - ', '-')}.csv",
                "w",
                newline="",
                encoding="utf-8",
            ) as fh:
                w = csv.writer(fh)
                w.writerow(
                    [
                        "Date",
                        "Wallet",
                        "Type",
                        "Category name",
                        "Amount",
                        "Currency",
                        "Note",
                        "Labels",
                        "Author",
                    ]
                )
                for t in rows:
                    utc = t.raw_date or t.when.astimezone(ZoneInfo("UTC")).strftime(
                        "%Y-%m-%dT%H:%M:%S+00:00"
                    )
                    w.writerow(
                        [
                            utc,
                            t.wallet,
                            t.type,
                            t.category,
                            f"{t.amount:.2f}".rstrip("0").rstrip("."),
                            t.currency,
                            t.note,
                            ",".join(t.labels),
                            AUTHOR,
                        ]
                    )
        self.write_rates(out / "nbu_rates_usd_eur.csv")
        self.write_statements(out / "mono-statements")
        self.silpo.write(out / "silpo")
        self.letters.write(out / "gmail")
        self.write_reference(out / "reference", currency)
        self.write_config(out)

    def write_rates(self, path: Path) -> None:
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(
                [
                    "Дата",
                    "Час",
                    "Код цифровий",
                    "Код літерний",
                    "Кількість одиниць",
                    "Назва валюти",
                    "Офіційний курс гривні, грн",
                    "Примітка",
                ]
            )
            for day, rates in sorted(self.rates.items()):
                if day in self.missing_rate_days:
                    continue
                w.writerow(
                    [f"{day:%d.%m.%Y}", "00.00", 840, "USD", 1, "Долар США", rates["USD"], ""]
                )
                w.writerow([f"{day:%d.%m.%Y}", "00.00", 978, "EUR", 1, "Євро", rates["EUR"], ""])

    def write_statements(self, folder: Path) -> None:
        """Bank lines for the card wallet: bank time a bit earlier than the Spendee entry."""
        header = [
            "Дата i час операції",
            "Деталі операції",
            "MCC",
            "Сума в валюті картки (UAH)",
            "Сума в валюті операції",
            "Валюта",
            "Курс",
            "Сума комісій (UAH)",
            "Сума кешбеку (UAH)",
            "Залишок після операції",
        ]
        by_year: dict[int, list] = {}
        balance = 20_000.0
        for t in self.tx:
            if t.wallet != CARD:
                continue
            bank = t.bank_when or t.when - timedelta(minutes=self.r.randint(0, 300))
            balance += t.amount
            if t.type == "Expense":
                shop = t.shop or self.r.choice(PEOPLE)
                mcc = t.mcc or MCC.get(t.category, 5999)
                cashback = f"{abs(t.amount) * 0.01:.2f}" if self.r.random() < 0.4 else "—"
            elif t.type == "Income":
                shop, mcc, cashback = t.shop or "Зарахування", 4829, "—"
            else:
                shop, mcc, cashback = ("Переказ між рахунками", 4829, "—")
            if shop in PEOPLE:
                mcc = 4829
            by_year.setdefault(bank.year, []).append(
                [
                    bank.strftime("%d.%m.%Y %H:%M:%S"),
                    shop,
                    mcc,
                    f"{t.amount:.2f}",
                    f"{t.amount:.2f}",
                    "UAH",
                    "—",
                    "—",
                    cashback,
                    f"{balance:.2f}",
                ]
            )
        for year, rows in by_year.items():
            with open(
                folder / f"mono_statement_{year}.csv", "w", newline="", encoding="utf-8"
            ) as fh:
                w = csv.writer(fh, quoting=csv.QUOTE_NONNUMERIC)
                w.writerow(header)
                w.writerows(reversed(rows))

    def write_reference(self, folder: Path, currency: dict) -> None:
        roles = {CARD: "card", CASH: "cash", SAVINGS: "savings", FX: "business", LOANS: "loan"}
        with open(folder / "wallets.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["wallet", "currency", "role", "comment"])
            for wallet, cur in currency.items():
                w.writerow([wallet, cur, roles[wallet], "демо"])
        used = {lab for t in self.tx for lab in t.labels}
        rows = list(self.label_rows)
        listed = {row["label"] for row in rows}
        extra = {
            "Employer": ("income_source", "Роботодавець"),
            "Freelance": ("income_source", "Фриланс"),
            "Mom": ("person", "Мама"),
            "Brother": ("person", "Брат"),
        }
        for lab in sorted(used - listed):
            kind, name = extra.get(lab, ("subcategory", LABEL_NAMES.get(lab, lab)))
            rows.append(dict(label=lab, type=kind, name=name))
        cols = ["label", "type", "name", "start_date", "end_date", "comment", "includes", "days"]
        with open(folder / "labels.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, cols)
            w.writeheader()
            for row in rows:
                if row["label"] in used:
                    w.writerow({c: row.get(c, "") for c in cols})
        lines = ["# Разові витрати демо-набору (вигадані).", "one_offs:"]
        for item in self.one_offs:
            lines += [
                f"  - name: {item['name']}",
                f"    approved: {self.end.isoformat()}",
                "    match:",
                f"      date: {item['date']}",
                f"      wallet: {item['wallet']}",
                f"      category: {item['category']}",
                f"      amount: {item['amount']:.0f}",
                "",
            ]
        (folder / "one_offs.yaml").write_text("\n".join(lines), encoding="utf-8")
        (folder / "merchant_aliases.csv").write_text(
            "merchant,same_as,comment\nGoCab,CityRide,демо: той самий сервіс таксі\n",
            encoding="utf-8",
        )
        with open(folder / "silpo_categories.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["category", "words", "comment"])
            w.writerows(categories_rows())
        (folder / "label_rules.csv").write_text(
            "label,merchant,note_contains,category,min_amount,max_amount,comment\n"
            "Coffee,Кав'ярня Зерно,,Restaurant,,,демо: кав'ярня з виписки\n",
            encoding="utf-8",
        )

    def write_config(self, out: Path) -> None:
        base = out.resolve()
        with contextlib.suppress(ValueError):
            base = base.relative_to(REPO_ROOT)
        base = base.as_posix()
        (out / "config.yaml").write_text(
            "# Демо-дані: усе вигадане, згенеровано tools/make_demo_data.py\n"
            f"{DEMO_MARKER}\n"
            f"spendee_dir: {base}/spendee\n"
            f"rates_file: {base}/nbu_rates_usd_eur.csv\n"
            f"reference_dir: {base}/reference\n"
            f"mono_statements_dir: {base}/mono-statements\n"
            f"mono_wallet: {CARD}\n"
            f"silpo_dir: {base}/silpo\n"
            f"gmail_dir: {base}/gmail\n"
            f"cache_dir: {base}/cache\n"
            "timezone: Europe/Kyiv\n",
            encoding="utf-8",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Згенерувати вигадані дані для демо дашборда")
    parser.add_argument(
        "--out", default=str(REPO_ROOT / "demo"), help="куди записати (за замовчуванням demo/)"
    )
    parser.add_argument(
        "--seed", type=int, default=None, help="число для повторення того самого набору"
    )
    parser.add_argument(
        "--years", type=float, default=None, help="скільки років даних (за замовчуванням 3-5)"
    )
    parser.add_argument(
        "--issues",
        action="store_true",
        help="додати типові проблеми в даних, щоб дашборд показав зауваження",
    )
    parser.add_argument(
        "--end", default=None, help="остання дата, РРРР-ММ-ДД (за замовчуванням сьогодні)"
    )
    args = parser.parse_args()

    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(1_000_000)
    end = date.fromisoformat(args.end) if args.end else datetime.now(KYIV).date()
    years = args.years if args.years else random.Random(seed).uniform(3, 5)
    start = end - timedelta(days=int(years * 365.25))
    gen = Generator(seed, start, end)
    gen.build()
    if args.issues:
        gen.inject_issues()
    gen.write(Path(args.out))
    print(
        f"Готово: {len(gen.tx)} транзакцій, {start:%d.%m.%Y} - {end:%d.%m.%Y}, seed {seed}. Папка: {args.out}"
    )


if __name__ == "__main__":
    main()
