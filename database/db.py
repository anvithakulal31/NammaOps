"""Database connectivity and query utilities (MySQL primary, optional SQLite test mode)."""

from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from typing import Any, Generator

import mysql.connector
from mysql.connector import pooling

from config import Config


_mysql_pool: pooling.MySQLConnectionPool | None = None


def reset_mysql_pool() -> None:
    """Clear the cached MySQL connection pool (e.g., after database fallback/switch)."""
    global _mysql_pool
    _mysql_pool = None


def _get_mysql_pool() -> pooling.MySQLConnectionPool:
    global _mysql_pool
    if _mysql_pool is None:
        pool_kwargs: dict[str, Any] = {
            "pool_name": "ops_copilot_pool",
            "pool_size": 2 if Config.IS_VERCEL else 8,
            "pool_reset_session": True,
            "host": Config.MYSQL_HOST,
            "port": Config.MYSQL_PORT,
            "user": Config.MYSQL_USER,
            "password": Config.MYSQL_PASSWORD,
            "database": Config.MYSQL_DATABASE,
            "charset": "utf8mb4",
            "autocommit": False,
            "connection_timeout": 6,
        }
        if Config.MYSQL_SSL_CA:
            pool_kwargs["ssl_ca"] = Config.MYSQL_SSL_CA
            pool_kwargs["ssl_verify_cert"] = True
        elif Config.MYSQL_SSL:
            pool_kwargs["ssl_disabled"] = False
        _mysql_pool = pooling.MySQLConnectionPool(**pool_kwargs)
    return _mysql_pool


def _adapt_sql_for_sqlite(sql: str) -> str:
    """Translate %s placeholders and simple MySQL functions for isolated sqlite_test mode."""
    adapted = sql.replace("%s", "?")
    adapted = re.sub(r"\bNOW\(\)", "CURRENT_TIMESTAMP", adapted, flags=re.IGNORECASE)
    adapted = re.sub(r"\bCURDATE\(\)", "DATE('now', 'localtime')", adapted, flags=re.IGNORECASE)
    return adapted


def _dict_factory(cursor: sqlite3.Cursor, row: tuple[Any, ...]) -> dict[str, Any]:
    return {col[0]: row[idx] for idx, col in enumerate(cursor.description)}


@contextmanager
def get_connection() -> Generator[Any, None, None]:
    """Yield a database connection and handle commit/rollback."""
    if Config.DB_MODE == "sqlite_test":
        Config.ensure_directories()
        conn = sqlite3.connect(Config.SQLITE_TEST_PATH, check_same_thread=False)
        conn.row_factory = _dict_factory
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        conn = _get_mysql_pool().get_connection()
        try:
            conn.ping(reconnect=True, attempts=1, delay=0)
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def fetch_all(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    with get_connection() as conn:
        if Config.DB_MODE == "sqlite_test":
            cur = conn.cursor()
            cur.execute(_adapt_sql_for_sqlite(sql), params)
            rows = cur.fetchall()
            cur.close()
            return [dict(r) for r in rows]
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params)
        rows = cur.fetchall()
        cur.close()
        return [dict(r) for r in rows]


def fetch_one(sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    rows = fetch_all(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: tuple[Any, ...] = ()) -> int:
    """Execute INSERT/UPDATE/DELETE and return affected row count."""
    with get_connection() as conn:
        if Config.DB_MODE == "sqlite_test":
            cur = conn.cursor()
            cur.execute(_adapt_sql_for_sqlite(sql), params)
            count = cur.rowcount
            cur.close()
            return count
        cur = conn.cursor()
        cur.execute(sql, params)
        count = cur.rowcount
        cur.close()
        return count


def execute_insert(sql: str, params: tuple[Any, ...] = ()) -> int:
    """Execute INSERT and return lastrowid."""
    with get_connection() as conn:
        if Config.DB_MODE == "sqlite_test":
            cur = conn.cursor()
            cur.execute(_adapt_sql_for_sqlite(sql), params)
            last_id = cur.lastrowid
            cur.close()
            return int(last_id)
        cur = conn.cursor()
        cur.execute(sql, params)
        last_id = cur.lastrowid
        cur.close()
        return int(last_id)


def test_db_connection() -> tuple[bool, str]:
    try:
        row = fetch_one("SELECT 1 AS ok")
        if row and row.get("ok") == 1:
            return True, f"Connected ({Config.DB_MODE})"
        return False, "Unexpected query result"
    except Exception as exc:
        return False, str(exc)
