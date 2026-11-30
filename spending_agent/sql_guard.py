"""Безпечне виконання SQL, який написала модель.

Модель може помилитися або піддатися prompt injection
(наприклад, якщо в описі транзакції буде текст «видали таблицю»).
Тому SQL від моделі ніколи не виконується «як є». Захист у три шари:

1. Перевірка тексту: лише один запит, лише SELECT/WITH, без небезпечних слів.
2. База відкривається в режимі read-only: SQLite фізично не дасть писати.
3. Authorizer SQLite дозволяє лише читання таблиць і виклик функцій.
   Будь-яка інша дія (PRAGMA, ATTACH, запис) відхиляється самою базою.

Плюс обмеження часу виконання і кількості рядків у відповіді.
"""
from __future__ import annotations

import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from .db import connect_readonly

MAX_ROWS = 100
TIMEOUT_SECONDS = 3.0

_STARTS_WITH_SELECT = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|attach|detach|pragma|vacuum|reindex|analyze)\b",
    re.IGNORECASE,
)

# Коди дій authorizer SQLite (https://sqlite.org/c3ref/c_alter_table.html)
_SQLITE_READ = 20
_SQLITE_SELECT = 21
_SQLITE_FUNCTION = 31
_SQLITE_RECURSIVE = 33
_ALLOWED_ACTIONS = {_SQLITE_READ, _SQLITE_SELECT, _SQLITE_FUNCTION, _SQLITE_RECURSIVE}


class UnsafeQueryError(ValueError):
    """Запит відхилено з міркувань безпеки."""


class QueryError(ValueError):
    """Запит безпечний, але містить помилку (синтаксис, неіснуюча колонка)."""


def validate(query: str) -> str:
    q = (query or "").strip().rstrip(";").strip()
    if not q:
        raise UnsafeQueryError("Порожній запит")
    if ";" in q:
        raise UnsafeQueryError("Дозволено лише один запит без ';' всередині")
    if not _STARTS_WITH_SELECT.match(q):
        raise UnsafeQueryError("Дозволені лише запити SELECT (або WITH ... SELECT)")
    match = _FORBIDDEN.search(q)
    if match:
        raise UnsafeQueryError(f"Заборонене слово в запиті: {match.group(0).upper()}")
    return q


def _authorizer(action: int, *_args) -> int:
    return sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY


def run_readonly(
    db_path: Path,
    query: str,
    max_rows: int = MAX_ROWS,
    timeout_s: float = TIMEOUT_SECONDS,
) -> dict:
    """Виконує перевірений SELECT і повертає {columns, rows, truncated}."""
    q = validate(query)
    with closing(connect_readonly(db_path)) as conn:
        conn.set_authorizer(_authorizer)
        deadline = time.monotonic() + timeout_s
        conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
        try:
            cursor = conn.execute(q)
            columns = [c[0] for c in cursor.description or []]
            rows = cursor.fetchmany(max_rows + 1)
        except sqlite3.DatabaseError as exc:
            message = str(exc)
            if "interrupted" in message:
                raise UnsafeQueryError(f"Запит виконувався довше {timeout_s:g} с і був зупинений") from exc
            if "not authorized" in message:
                raise UnsafeQueryError("Запит намагався виконати заборонену дію") from exc
            raise QueryError(message) from exc
    return {
        "columns": columns,
        "rows": [list(r) for r in rows[:max_rows]],
        "truncated": len(rows) > max_rows,
    }
