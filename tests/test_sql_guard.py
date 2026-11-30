"""Тести захисту SQL: агент не повинен мати змоги змінити дані."""
import sqlite3
from contextlib import closing

import pytest

from spending_agent.demo_data import build_demo_db
from spending_agent.sql_guard import QueryError, UnsafeQueryError, run_readonly, validate


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("data") / "demo.db"
    build_demo_db(path)
    return path


def count_rows(path):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]


def test_select_works(demo_db):
    result = run_readonly(demo_db, "SELECT category, COUNT(*) AS n FROM transactions GROUP BY category")
    assert result["columns"] == ["category", "n"]
    assert len(result["rows"]) > 5


@pytest.mark.parametrize("query", [
    "DELETE FROM transactions",
    "UPDATE transactions SET amount = 0",
    "DROP TABLE transactions",
    "SELECT 1; DELETE FROM transactions",
    "PRAGMA table_info(transactions)",
    "ATTACH DATABASE 'x.db' AS x",
    "WITH t AS (SELECT 1) DELETE FROM transactions",
    "",
])
def test_dangerous_queries_rejected(demo_db, query):
    before = count_rows(demo_db)
    with pytest.raises(UnsafeQueryError):
        run_readonly(demo_db, query)
    assert count_rows(demo_db) == before


def test_trailing_semicolon_is_fine():
    assert validate("SELECT 1;") == "SELECT 1"


def test_pragma_function_blocked_by_authorizer(demo_db):
    # Проходить перевірку тексту (немає слова PRAGMA), але база сама відхиляє
    with pytest.raises((UnsafeQueryError, QueryError)):
        run_readonly(demo_db, "SELECT * FROM sqlite_master WHERE 0 UNION SELECT load_extension('evil'),1,1,1,1")


def test_endless_query_is_stopped(demo_db):
    endless = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT COUNT(*) FROM c"
    with pytest.raises(UnsafeQueryError, match="зупинений"):
        run_readonly(demo_db, endless, timeout_s=0.5)


def test_result_is_truncated(demo_db):
    result = run_readonly(demo_db, "SELECT * FROM transactions", max_rows=10)
    assert len(result["rows"]) == 10
    assert result["truncated"] is True


def test_sql_error_is_reported(demo_db):
    with pytest.raises(QueryError):
        run_readonly(demo_db, "SELECT no_such_column FROM transactions")
