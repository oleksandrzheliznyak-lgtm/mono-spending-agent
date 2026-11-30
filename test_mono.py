"""Перевірка підключення до monobank API.

Виводить лише кількість і типи рахунків, без балансів та імені,
щоб особисті фінансові дані не потрапляли в консоль.
"""
import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()  # читає змінні з файлу .env у поточній папці

token = os.getenv("MONO_TOKEN")
if not token:
    sys.exit("Немає MONO_TOKEN. Створіть файл .env за зразком .env.example")

response = httpx.get(
    "https://api.monobank.ua/personal/client-info",
    headers={"X-Token": token},
    timeout=20,
)

if response.status_code == 403:
    sys.exit("monobank відхилив токен (403). Перевірте, що токен скопійовано повністю.")
if response.status_code == 429:
    sys.exit("Забагато запитів (429). Зачекайте хвилину і спробуйте знову.")
response.raise_for_status()

info = response.json()
accounts = info.get("accounts", [])

print(f"Підключено до monobank. Рахунків: {len(accounts)}")
for acc in accounts:
    # 980 = гривня, 840 = долар, 978 = євро (коди ISO 4217)
    print(f"  тип: {acc['type']:<10} валюта: {acc['currencyCode']}")
