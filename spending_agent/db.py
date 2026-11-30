"""База транзакцій у SQLite."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id          TEXT PRIMARY KEY,
    datetime    TEXT NOT NULL,
    date        TEXT NOT NULL,
    description TEXT NOT NULL,
    mcc         INTEGER,
    category    TEXT NOT NULL,
    amount      REAL NOT NULL,
    balance     REAL
);
CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(date);
CREATE INDEX IF NOT EXISTS idx_tx_category ON transactions(category);
"""

# Опис схеми для моделі: що означає кожна колонка.
SCHEMA_FOR_LLM = """\
Таблиця transactions (SQLite), одна транзакція на рядок:
- id TEXT: ідентифікатор
- datetime TEXT: 'YYYY-MM-DD HH:MM:SS', київський час
- date TEXT: 'YYYY-MM-DD'
- description TEXT: назва продавця або опис (наприклад 'Сільпо', 'Bolt', 'Netflix')
- mcc INTEGER: код категорії продавця
- category TEXT: категорія українською (наприклад 'Продукти', 'Таксі')
- amount REAL: сума в гривнях; ВІД'ЄМНА = витрата, ДОДАТНА = надходження
- balance REAL: залишок на рахунку після операції"""


def connect(path: Path) -> sqlite3.Connection:
    """Підключення для запису (лише для завантажувачів даних, не для агента)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    return conn


def connect_readonly(path: Path) -> sqlite3.Connection:
    """Підключення лише на читання: SQLite сам заборонить будь-який запис."""
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def insert_transactions(conn: sqlite3.Connection, rows: list[dict]) -> int:
    conn.executemany(
        """INSERT OR REPLACE INTO transactions
           (id, datetime, date, description, mcc, category, amount, balance)
           VALUES (:id, :datetime, :date, :description, :mcc, :category, :amount, :balance)""",
        rows,
    )
    conn.commit()
    return len(rows)


def date_range(path: Path) -> tuple[str, str]:
    with closing(connect_readonly(path)) as conn:
        start, end = conn.execute("SELECT MIN(date), MAX(date) FROM transactions").fetchone()
    return start, end


def categories(path: Path) -> list[str]:
    with closing(connect_readonly(path)) as conn:
        rows = conn.execute("SELECT DISTINCT category FROM transactions ORDER BY category")
        return [r[0] for r in rows]
