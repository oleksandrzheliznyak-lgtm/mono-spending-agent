"""Генератор правдоподібних транзакцій вигаданого користувача.

Публічне демо працює лише на цих даних: справжні транзакції
нікуди не викладаються. Генератор детермінований (фіксований seed),
тому тестові запитання мають стабільні правильні відповіді.

Що закладено в дані, щоб агенту було що знаходити:
- зарплата 5-го числа і фриланс у деякі місяці;
- щоденні дрібні витрати: кава, продукти, транспорт, таксі;
- більше ресторанів і доставки на вихідних;
- щомісячні підписки з фіксованою ціною;
- комуналка, що росте з настанням холодів (сезонність);
- одна велика нетипова покупка в жовтні (аномалія).
"""
from __future__ import annotations

import random
from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path

from . import db
from .categories import categorize

START = date(2026, 6, 1)
END = date(2026, 11, 28)
OPENING_BALANCE = 18_000.0

# (день місяця, назва, MCC, ціна)
SUBSCRIPTIONS = [
    (1, "Київстар", 4814, 250.0),
    (3, "Spotify", 4899, 169.0),
    (8, "Sport Life", 7997, 1100.0),
    (12, "Netflix", 4899, 349.0),
    (21, "Apple iCloud", 5818, 49.0),
    (27, "YouTube Premium", 4899, 149.0),
]

# Комуналка за місяцями: опалювальний сезон дорожчий
UTILITIES = {6: 1150, 7: 1080, 8: 1020, 9: 1240, 10: 1950, 11: 2650}

GROCERIES = ["Сільпо", "АТБ", "Novus", "Fora"]
COFFEE = ["Aroma Kava", "Lviv Croissants", "One Love Espresso"]
RESTAURANTS = ["Пузата Хата", "Сушия", "Musafir", "Chachapuri"]
TAXI = ["Bolt", "Uklon"]
DELIVERY = ["Glovo", "Bolt Food"]
CLOTHES = ["Zara", "Reserved", "Intertop"]


def generate(seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    raw: list[tuple[datetime, str, int, float]] = []

    def add(d: date, hour: int, minute: int, description: str, mcc: int, amount: float) -> None:
        moment = datetime.combine(d, time(hour, minute, rng.randint(0, 59)))
        raw.append((moment, description, mcc, round(amount, 2)))

    d = START
    while d <= END:
        weekend = d.weekday() >= 5
        friday_or_saturday = d.weekday() in (4, 5)

        # Доходи
        if d.day == 5:
            add(d, 10, 2, "Зарплата ТОВ «Альфа Софт»", 4829, 31_500)
        if d.day == 24 and d.month in (7, 9, 11):
            add(d, 16, 40, "Payoneer", 4829, rng.choice([8_200, 9_600, 11_400]))

        # Підписки та регулярні платежі
        for day, name, mcc, price in SUBSCRIPTIONS:
            if d.day == day:
                add(d, 9, rng.randint(0, 50), name, mcc, -price)

        if d.day == 15:
            add(d, 19, 10, "Оплата комунальних послуг", 4900,
                -(UTILITIES[d.month] + rng.uniform(-40, 40)))

        # Продукти: частіше й більші чеки на вихідних
        if rng.random() < (0.55 if weekend else 0.35):
            low, high = (450, 1400) if weekend else (160, 750)
            add(d, rng.randint(17, 21), rng.randint(0, 59), rng.choice(GROCERIES), 5411,
                -rng.uniform(low, high))

        # Кава в будні
        if not weekend and rng.random() < 0.65:
            add(d, rng.randint(8, 10), rng.randint(0, 59), rng.choice(COFFEE), 5814,
                -rng.uniform(55, 135))

        # Метро в будні
        if not weekend and rng.random() < 0.8:
            add(d, 8, rng.randint(0, 40), "Київ Цифровий", 4111, -8.0)

        # Таксі: частіше в п'ятницю й суботу ввечері
        if rng.random() < (0.5 if friday_or_saturday else 0.18):
            add(d, rng.choice([8, 21, 23]), rng.randint(0, 59), rng.choice(TAXI), 4121,
                -rng.uniform(95, 340))

        # Доставка їжі
        if rng.random() < (0.32 if weekend else 0.12):
            add(d, rng.randint(19, 22), rng.randint(0, 59), rng.choice(DELIVERY), 5812,
                -rng.uniform(260, 640))

        # Ресторани на вихідних
        if weekend and rng.random() < 0.5:
            add(d, rng.randint(13, 20), rng.randint(0, 59), rng.choice(RESTAURANTS), 5812,
                -rng.uniform(320, 980))

        # Рідкісні витрати
        if rng.random() < 0.05:
            add(d, 18, rng.randint(0, 59), "Аптека Доброго Дня", 5912, -rng.uniform(120, 650))
        if rng.random() < 0.03:
            add(d, 15, rng.randint(0, 59), rng.choice(CLOTHES), 5651, -rng.uniform(900, 3200))
        if rng.random() < 0.04:
            add(d, 20, rng.randint(0, 59), "Multiplex", 7832, -rng.uniform(180, 420))
        if rng.random() < 0.06:
            add(d, rng.randint(10, 22), rng.randint(0, 59), "Переказ на картку", 4829,
                -rng.choice([200, 300, 500, 800, 1000, 1500]))

        d += timedelta(days=1)

    # Аномалія: велика разова покупка
    add(date(2026, 10, 17), 15, 42, "Comfy", 5732, -38_999.0)

    raw.sort(key=lambda r: r[0])
    rows = []
    balance = OPENING_BALANCE
    for i, (moment, description, mcc, amount) in enumerate(raw, start=1):
        balance = round(balance + amount, 2)
        rows.append({
            "id": f"demo-{i:05d}",
            "datetime": moment.strftime("%Y-%m-%d %H:%M:%S"),
            "date": moment.strftime("%Y-%m-%d"),
            "description": description,
            "mcc": mcc,
            "category": categorize(description, mcc, amount),
            "amount": amount,
            "balance": balance,
        })
    return rows


def build_demo_db(path: Path) -> int:
    if path.exists():
        path.unlink()
    with closing(db.connect(path)) as conn:
        return db.insert_transactions(conn, generate())


def ensure_demo_db(path: Path) -> None:
    """Створює демо-базу, якщо її ще немає (зокрема на сервері після деплою)."""
    if not path.exists():
        build_demo_db(path)


if __name__ == "__main__":
    from .config import db_path

    target = db_path("demo")
    count = build_demo_db(target)
    print(f"Демо-база готова: {count} транзакцій -> {target}")
