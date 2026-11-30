"""Завантаження ваших справжніх транзакцій з monobank API у локальну базу.

Запуск:  python -m spending_agent.mono_loader --days 90

Обмеження API monobank: один запит виписки на хвилину і не більше
31 доби за один запит. Тому 90 днів завантажуються кілька хвилин.
Скрипт виводить лише кількість транзакцій, а не їхній вміст.
"""
from __future__ import annotations

import argparse
import sys
import time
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


def _get(client: httpx.Client, url: str) -> list[dict]:
    while True:
        response = client.get(url)
        if response.status_code == 429:
            print("  ліміт API, чекаю хвилину…")
            time.sleep(PAUSE_SECONDS)
            continue
        if response.status_code == 403:
            sys.exit("monobank відхилив токен (403). Перевірте MONO_TOKEN у .env")
        response.raise_for_status()
        return response.json()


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


def load(days: int, account: str = "0") -> int:
    token = setting("MONO_TOKEN")
    if not token:
        sys.exit("Немає MONO_TOKEN. Додайте токен з https://api.monobank.ua у файл .env")

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    total = 0
    first_request = True

    with httpx.Client(base_url=API, headers={"X-Token": token}, timeout=30) as client, \
            closing(db.connect(db_path("real"))) as conn:
        window_end = end
        while window_end > start:
            window_start = max(start, window_end - WINDOW)
            to_ts = int(window_end.timestamp())
            while True:
                if not first_request:
                    time.sleep(PAUSE_SECONDS)
                first_request = False
                items = _get(client, f"/personal/statement/{account}/{int(window_start.timestamp())}/{to_ts}")
                total += db.insert_transactions(conn, [_to_row(i) for i in items])
                print(f"  {window_start:%Y-%m-%d} – {window_end:%Y-%m-%d}: +{len(items)} (усього {total})")
                if len(items) < PAGE_SIZE:
                    break
                to_ts = items[-1]["time"]  # найстаріша транзакція сторінки
            window_end = window_start
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Завантажити виписку monobank у data/mono.db")
    parser.add_argument("--days", type=int, default=90, help="за скільки днів (типово 90)")
    parser.add_argument("--account", default="0", help="id рахунку, 0 = основна гривнева картка")
    args = parser.parse_args()
    count = load(args.days, args.account)
    print(f"Готово: {count} транзакцій у {db_path('real')}. Запустіть з DATA_MODE=real у .env")
