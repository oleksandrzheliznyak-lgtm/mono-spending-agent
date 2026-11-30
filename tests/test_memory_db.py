"""База в пам'яті для виписки, яку користувач підключив у вебчаті."""
import sqlite3
import uuid

import pytest

from spending_agent import db
from spending_agent.mono_loader import _to_row
from spending_agent.sql_guard import UnsafeQueryError, run_readonly
from spending_agent.subscriptions import find_subscriptions


def _rows():
    rows = []
    for i, month in enumerate([8, 9, 10, 11]):
        rows.append({
            "id": f"s{i}", "datetime": f"2026-{month:02d}-03 10:00:00", "date": f"2026-{month:02d}-03",
            "description": "Netflix", "mcc": 4899, "category": "Підписки", "amount": -349.0, "balance": 0,
        })
    rows.append({
        "id": "c1", "datetime": "2026-11-10 09:00:00", "date": "2026-11-10",
        "description": "Сільпо", "mcc": 5411, "category": "Продукти", "amount": -512.4, "balance": 0,
    })
    return rows


@pytest.fixture
def memory():
    ref, keeper = db.memory_db(f"test_{uuid.uuid4().hex}")
    db.insert_transactions(keeper, _rows())
    yield ref, keeper
    keeper.close()


def test_agent_queries_work_on_memory_db(memory):
    ref, _ = memory
    result = run_readonly(ref, "SELECT ROUND(SUM(-amount), 2) FROM transactions WHERE amount < 0")
    assert result["rows"] == [[1908.4]]
    assert db.date_range(ref) == ("2026-08-03", "2026-11-10")
    assert [s["name"] for s in find_subscriptions(ref)] == ["Netflix"]


def test_memory_db_is_read_only_for_agent(memory):
    ref, _ = memory
    with pytest.raises(UnsafeQueryError):
        run_readonly(ref, "DELETE FROM transactions")
    conn = db.connect_readonly(ref)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM transactions")
    conn.close()


def test_data_disappears_after_forget():
    ref, keeper = db.memory_db(f"test_{uuid.uuid4().hex}")
    db.insert_transactions(keeper, _rows())
    keeper.close()
    conn = db.connect_readonly(ref)
    with pytest.raises(sqlite3.OperationalError):  # таблиці вже немає
        conn.execute("SELECT COUNT(*) FROM transactions")
    conn.close()


def test_mono_item_to_row_converts_kopecks_and_timezone():
    item = {"id": "x", "time": 1764583200, "description": "Сільпо", "mcc": 5411,
            "amount": -51240, "balance": 1000000}
    row = _to_row(item)
    assert row["amount"] == -512.4
    assert row["balance"] == 10000.0
    assert row["category"] == "Продукти"
    assert row["datetime"] == "2025-12-01 12:00:00"  # 10:00 UTC = 12:00 у Києві взимку
