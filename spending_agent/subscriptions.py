"""Пошук регулярних платежів (підписки, зв'язок, спортзал).

Звичайний алгоритм без ШІ: платіж вважається регулярним, якщо
та сама сума в того самого продавця повторюється щонайменше
в `min_months` різних місяцях з інтервалом близько місяця.
"""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path
from statistics import median

from .db import connect_readonly


def find_subscriptions(db_path: Path, min_months: int = 3) -> list[dict]:
    with closing(connect_readonly(db_path)) as conn:
        rows = conn.execute(
            "SELECT description, amount, date FROM transactions WHERE amount < 0 ORDER BY date"
        ).fetchall()

    groups: dict[tuple[str, float], list[date]] = defaultdict(list)
    for description, amount, day in rows:
        groups[(description, round(-amount, 2))].append(date.fromisoformat(day))

    found = []
    for (name, price), days in groups.items():
        months = {(d.year, d.month) for d in days}
        if len(months) < min_months:
            continue
        gaps = [(b - a).days for a, b in zip(days, days[1:])]
        if not gaps or not 25 <= median(gaps) <= 35:
            continue  # повторюється, але не щомісяця (наприклад, щоденне метро)
        found.append({
            "name": name,
            "monthly_price": price,
            "yearly_cost": round(price * 12, 2),
            "payments": len(days),
            "last_payment": days[-1].isoformat(),
        })
    return sorted(found, key=lambda s: s["monthly_price"], reverse=True)
