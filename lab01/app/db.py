"""PostgreSQL access layer (asyncpg connection pool).

The pool is created lazily (min_size=0), so the service starts even when the
database is down. Every operation acquires a connection on demand, which means
the service recovers by itself as soon as the database is back.
"""

import asyncio
import logging
from datetime import datetime
from typing import Any

import asyncpg

from app.config import settings

log = logging.getLogger("app.db")

_pool: asyncpg.Pool | None = None
_schema_ready = False
_schema_lock = asyncio.Lock()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS notes (
    id         BIGSERIAL PRIMARY KEY,
    text       TEXT        NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


class DatabaseUnavailable(Exception):
    """Raised when the database cannot be reached in time."""


async def init_pool() -> None:
    global _pool
    _pool = await asyncpg.create_pool(
        host=settings.db_host,
        port=settings.db_port,
        user=settings.db_user,
        password=settings.db_password,
        database=settings.db_name,
        min_size=0,
        max_size=settings.db_pool_size,
        timeout=settings.db_timeout,  # connection establishment timeout
        command_timeout=5,
    )
    log.info("DB pool created for %s:%s/%s", settings.db_host, settings.db_port, settings.db_name)


async def close_pool() -> None:
    global _pool
    if _pool is None:
        return
    try:
        await asyncio.wait_for(_pool.close(), timeout=3)
    except Exception:  # noqa: BLE001 - shutting down anyway
        _pool.terminate()
    _pool = None
    log.info("DB pool closed")


async def _ensure_schema(conn: asyncpg.Connection) -> None:
    """Create tables once. The advisory lock makes it safe for many instances."""
    global _schema_ready
    if _schema_ready:
        return
    async with _schema_lock:
        if _schema_ready:
            return
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(20260001)")
            await conn.execute(SCHEMA_SQL)
        _schema_ready = True
        log.info("DB schema is ready")


async def _run(operation) -> Any:
    """Acquire a connection, make sure the schema exists, run the operation."""
    if _pool is None:
        raise DatabaseUnavailable("pool is not initialised")
    try:
        async with _pool.acquire(timeout=settings.db_timeout) as conn:
            await _ensure_schema(conn)
            return await operation(conn)
    except (OSError, asyncio.TimeoutError, asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
        raise DatabaseUnavailable(f"{type(exc).__name__}: {exc}") from exc


async def ping() -> bool:
    """True when the database answers a trivial query within the timeout."""

    async def op(conn: asyncpg.Connection) -> bool:
        return await conn.fetchval("SELECT 1", timeout=settings.db_timeout) == 1

    try:
        return await asyncio.wait_for(_run(op), timeout=settings.db_timeout + 0.5)
    except (DatabaseUnavailable, asyncio.TimeoutError) as exc:
        log.warning("DB health check failed: %s", exc or type(exc).__name__)
        return False


async def add_note(text: str) -> dict[str, Any]:
    async def op(conn: asyncpg.Connection) -> dict[str, Any]:
        row = await conn.fetchrow(
            "INSERT INTO notes (text) VALUES ($1) RETURNING id, text, created_at", text
        )
        return _note(row)

    return await _run(op)


async def list_notes(limit: int) -> list[dict[str, Any]]:
    async def op(conn: asyncpg.Connection) -> list[dict[str, Any]]:
        rows = await conn.fetch(
            "SELECT id, text, created_at FROM notes ORDER BY id DESC LIMIT $1", limit
        )
        return [_note(row) for row in rows]

    return await _run(op)


def _note(row: asyncpg.Record) -> dict[str, Any]:
    created: datetime = row["created_at"]
    return {"id": row["id"], "text": row["text"], "created_at": created.isoformat()}
