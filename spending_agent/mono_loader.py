"""Завантаження справжніх транзакцій з monobank API.

Два способи:
- локально в файл:  python -m spending_agent.mono_loader --days 90
- у вебчаті: користувач вводить свій токен, виписка потрапляє в базу
  в пам'яті сесії (див. app.py) і нікуди не зберігається.

Обмеження API monobank: один запит виписки на хвилину і не більше
31 доби за один запит. Тому 90 днів завантажуються близько двох хвилин.
Код ніколи не виводить токен і вміст транзакцій, лише їхню кількість.
"""
from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from . import db
from .categories import categorize
from .config import db_path, setting

API = "https://api.monobank.ua"
KYIV = ZoneInfo("Europe/Kyiv")
WINDOW = timedelta(days=30)
PAUSE_SECONDS = 61
PAGE_SIZE = 500  # якщо прийшло 500 записів, за цей період є ще


class MonoError(RuntimeError):
    """Помилка monobank API, зрозуміла користувачу."""


def _get(client: httpx.Client, url: str, wait: Callable[[str], None]) -> list[dict]:
    for _ in range(3):
        response = client.get(url)
        if response.status_code == 429:
            wait("monobank дозволяє один запит на хвилину, чекаю…")
            time.sleep(PAUSE_SECONDS)
            continue
        if response.status_code in (401, 403):
            raise MonoError("monobank відхилив токен. Перевірте, що скопіювали його повністю.")
        if response.status_code >= 400:
            raise MonoError(f"monobank повернув помилку {response.status_code}. Спробуйте пізніше.")
        return response.json()
    raise MonoError("monobank не відповідає через ліміт запитів. Спробуйте за кілька хвилин.")


def _to_row(item: dict) -> dict:
    moment = datetime.fromtimestamp(item["time"], tz=timezone.utc).astimezone(KYIV)
    amount = item["amount"] / 100  # API повертає суми в копійках
    description = item.get("description", "")
    mcc = item.get("mcc")
    return {
        "id": item["id"],
        "datetime": moment.strftime("%Y-%m-%d %H:%M:%S"),
        "date": moment.strftime("%Y-%m-%d"),
        "description": description,
        "mcc": mcc,
        "category": categorize(description, mcc, amount),
        "amount": amount,
        "balance": item.get("balance", 0) / 100,
    }


def fetch_statement(
    token: str,
    days: int,
    account: str = "0",
    progress: Callable[[str], None] = print,
) -> list[dict]:
    """Забрати виписку за останні `days` днів і повернути рядки для бази.

    `progress` отримує короткі повідомлення про хід (без сум і описів).
    """
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    rows: list[dict] = []
    first_request = True

    with httpx.Client(base_url=API, headers={"X-Token": token.strip()}, timeout=30) as client:
        window_end = end
        while window_end > start:
            window_start = max(start, window_end - WINDOW)
            to_ts = int(window_end.timestamp())
            while True:
                if not first_request:
                    progress("Наступна частина виписки через хвилину (ліміт monobank)…")
                    time.sleep(PAUSE_SECONDS)
                first_request = False
                items = _get(
                    client,
                    f"/personal/statement/{account}/{int(window_start.timestamp())}/{to_ts}",
                    progress,
                )
                rows += [_to_row(i) for i in items]
                progress(f"{window_start:%d.%m} – {window_end:%d.%m}: {len(items)} операцій")
                if len(items) < PAGE_SIZE:
                    break
                to_ts = items[-1]["time"]  # найстаріша транзакція сторінки
            window_end = window_start
    return rows


def load(days: int, account: str = "0") -> int:
    token = setting("MONO_TOKEN")
    if not token:
        sys.exit("Немає MONO_TOKEN. Додайте токен з https://api.monobank.ua у файл .env")
    try:
        rows = fetch_statement(token, days, account)
    except MonoError as exc:
        sys.exit(str(exc))
    with closing(db.connect(db_path("real"))) as conn:
        return db.insert_transactions(conn, rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Завантажити виписку monobank у data/mono.db")
    parser.add_argument("--days", type=int, default=90, help="за скільки днів (типово 90)")
    parser.add_argument("--account", default="0", help="id рахунку, 0 = основна гривнева картка")
    args = parser.parse_args()
    count = load(args.days, args.account)
    print(f"Готово: {count} транзакцій у {db_path('real')}. Запустіть з DATA_MODE=real у .env")
