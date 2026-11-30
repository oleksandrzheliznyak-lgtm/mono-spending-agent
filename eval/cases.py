"""Тестові запитання для перевірки точності агента на демо-даних.

Правильні відповіді не записані руками, а обчислюються еталонним SQL
прямо з бази. Так вони завжди відповідають даним.

Типи перевірок:
- number:   у відповіді агента має бути кожне з очікуваних чисел (допуск 1% або 1 грн);
- contains: у відповіді мають бути всі очікувані слова (без урахування регістру).
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

WEEKDAYS = {  # strftime('%w'): 0 = неділя
    "0": "неділ", "1": "понеділ", "2": "вівтор", "3": "серед",
    "4": "четвер", "5": "п'ятниц", "6": "субот",
}
MONTHS = {
    "06": "черв", "07": "лип", "08": "серп", "09": "верес", "10": "жовт", "11": "листопад",
}

CASES = [
    {
        "question": "Скільки всього я витратив у листопаді 2026?",
        "kind": "number",
        "sql": ["SELECT -SUM(amount) FROM transactions WHERE amount < 0 AND date >= '2026-11-01' AND date < '2026-12-01'"],
    },
    {
        "question": "Скільки я витратив на таксі в жовтні?",
        "kind": "number",
        "sql": ["SELECT -SUM(amount) FROM transactions WHERE category = 'Таксі' AND date >= '2026-10-01' AND date < '2026-11-01'"],
    },
    {
        "question": "Скільки разів я купував каву у вересні?",
        "kind": "number",
        "sql": ["SELECT COUNT(*) FROM transactions WHERE category = 'Кава' AND date >= '2026-09-01' AND date < '2026-10-01'"],
    },
    {
        "question": "Скільки я заробив у липні?",
        "kind": "number",
        "sql": ["SELECT SUM(amount) FROM transactions WHERE category = 'Дохід' AND date >= '2026-07-01' AND date < '2026-08-01'"],
    },
    {
        "question": "Скільки всього я витратив у Сільпо?",
        "kind": "number",
        "sql": ["SELECT -SUM(amount) FROM transactions WHERE description = 'Сільпо' AND amount < 0"],
    },
    {
        "question": "Який у мене середній чек на продукти?",
        "kind": "number",
        "sql": ["SELECT -AVG(amount) FROM transactions WHERE category = 'Продукти'"],
    },
    {
        "question": "Порівняй мої витрати на доставку їжі у вересні та жовтні.",
        "kind": "number",
        "sql": [
            "SELECT -SUM(amount) FROM transactions WHERE category = 'Доставка їжі' AND date >= '2026-09-01' AND date < '2026-10-01'",
            "SELECT -SUM(amount) FROM transactions WHERE category = 'Доставка їжі' AND date >= '2026-10-01' AND date < '2026-11-01'",
        ],
    },
    {
        "question": "Скільки я в середньому витрачаю на ресторани за місяць (кафе та ресторани)?",
        "kind": "number",
        "sql": ["SELECT -SUM(amount) / 6.0 FROM transactions WHERE category = 'Кафе та ресторани'"],
    },
    {
        "question": "Яка була моя найбільша покупка і де?",
        "kind": "contains_sql",
        "sql": "SELECT description FROM transactions WHERE amount < 0 ORDER BY amount ASC LIMIT 1",
    },
    {
        "question": "На яку категорію я витратив найбільше за весь час?",
        "kind": "contains_sql",
        "sql": "SELECT category FROM transactions WHERE amount < 0 GROUP BY category ORDER BY SUM(amount) ASC LIMIT 1",
    },
    {
        "question": "У якому місяці комунальні послуги коштували найдорожче?",
        "kind": "contains_sql",
        "sql": "SELECT substr(date, 6, 2) FROM transactions WHERE category = 'Комунальні послуги' ORDER BY amount ASC LIMIT 1",
        "map": MONTHS,
    },
    {
        "question": "У який день тижня я сумарно витрачаю найбільше?",
        "kind": "contains_sql",
        "sql": "SELECT strftime('%w', date) FROM transactions WHERE amount < 0 GROUP BY 1 ORDER BY SUM(amount) ASC LIMIT 1",
        "map": WEEKDAYS,
    },
    {
        "question": "Які в мене є регулярні підписки на сервіси?",
        "kind": "contains",
        "expected": ["netflix", "spotify", "icloud", "youtube"],
    },
    {
        "question": "Скільки я плачу за Netflix на рік?",
        "kind": "number",
        "sql": ["SELECT -amount * 12 FROM transactions WHERE description = 'Netflix' LIMIT 1"],
    },
    {
        "question": "Скільки грошей я переказав на інші картки за весь час?",
        "kind": "number",
        "sql": ["SELECT -SUM(amount) FROM transactions WHERE description = 'Переказ на картку'"],
    },
]


def expected_for(case: dict, db_path: Path) -> list:
    """Обчислює очікувані значення для запитання з бази."""
    kind = case["kind"]
    if kind == "contains":
        return case["expected"]
    with closing(sqlite3.connect(db_path)) as conn:
        if kind == "number":
            return [round(conn.execute(q).fetchone()[0], 2) for q in case["sql"]]
        value = str(conn.execute(case["sql"]).fetchone()[0])
    mapping = case.get("map")
    return [mapping[value] if mapping else value.lower()]
