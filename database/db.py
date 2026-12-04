"""Database connection and initialization utilities for SmartAttend AI."""

from __future__ import annotations

import ssl
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator, Iterable, Optional

import pymysql
from pymysql.cursors import DictCursor

from config.settings import Config


def get_connection(use_database: bool = True) -> pymysql.connections.Connection:
    """Create a new PyMySQL connection configured with DictCursor."""
    params: dict[str, Any] = {
        "host": Config.MYSQL_HOST,
        "port": Config.MYSQL_PORT,
        "user": Config.MYSQL_USER,
        "password": Config.MYSQL_PASSWORD,
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "autocommit": False,
        "connect_timeout": 10,
    }
    if use_database:
        params["database"] = Config.MYSQL_DATABASE
    if Config.MYSQL_SSL_CA:
        params["ssl"] = {"ca": Config.MYSQL_SSL_CA}
    elif Config.MYSQL_SSL_REQUIRED:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        params["ssl"] = ctx
    return pymysql.connect(**params)


@contextmanager
def db_cursor(
    commit: bool = False, use_database: bool = True
) -> Generator[DictCursor, None, None]:
    """Context manager yielding a MySQL DictCursor with automatic commit/rollback."""
    conn = get_connection(use_database=use_database)
    try:
        with conn.cursor() as cursor:
            yield cursor
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def execute_query(
    sql: str,
    params: Optional[Iterable[Any] | dict[str, Any]] = None,
    *,
    fetch_one: bool = False,
    fetch_all: bool = False,
    commit: bool = False,
) -> Any:
    """Execute a parameterized SQL query safely."""
    with db_cursor(commit=commit) as cursor:
        cursor.execute(sql, params)
        if fetch_one:
            return cursor.fetchone()
        if fetch_all:
            return cursor.fetchall()
        return cursor.lastrowid


def execute_sql_script(script_path: Path, use_database: bool = False) -> None:
    """Execute a multi-statement SQL file, adapting target database name for cloud MySQL."""
    raw_sql = script_path.read_text(encoding="utf-8")
    target_db = Config.MYSQL_DATABASE.replace("`", "")
    statements = []
    current: list[str] = []
    for line in raw_sql.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        current.append(line)
        if stripped.endswith(";"):
            stmt = "\n".join(current)
            if use_database and (
                stmt.upper().startswith("CREATE DATABASE") or stmt.upper().startswith("USE ")
            ):
                current = []
                continue
            stmt = stmt.replace("smartattend_ai", f"`{target_db}`")
            statements.append(stmt)
            current = []
    if current:
        statements.append("\n".join(current).replace("smartattend_ai", f"`{target_db}`"))

    with db_cursor(commit=True, use_database=use_database) as cursor:
        for stmt in statements:
            cursor.execute(stmt)


def get_system_setting(key: str, default: str) -> str:
    """Fetch a configurable setting from system_settings or fall back to default."""
    try:
        row = execute_query(
            "SELECT setting_value FROM system_settings WHERE setting_key = %s",
            (key,),
            fetch_one=True,
        )
        if row and row.get("setting_value") is not None:
            return str(row["setting_value"])
    except Exception:
        pass
    return default
