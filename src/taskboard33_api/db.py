"""Postgres access: the only module that talks to the database."""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import psycopg
import structlog
from psycopg.conninfo import make_conninfo

logger = structlog.get_logger(__name__)

_LOCK_SQL = "SELECT pg_advisory_xact_lock(7283940112233)"
_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS tasks (
    id uuid PRIMARY KEY,
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 200),
    due_date date NULL,
    created_at timestamptz NOT NULL
)
"""
_CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS tasks_created_at_id_idx ON tasks (created_at, id)"
_PING_SQL = "SELECT 1"

_MAPPED_ERRORS = (psycopg.OperationalError, psycopg.InterfaceError, TimeoutError, OSError)


class DatabaseUnavailable(Exception):  # noqa: N818
    """The database cannot be reached in time. The message never contains the URL."""


def _conninfo_from_env() -> str:
    url = os.environ.get("DATABASE_URL", "")
    url = re.sub(r"^postgresql\+[A-Za-z0-9_]+://", "postgresql://", url)
    return url


class Database:
    CONNECT_TIMEOUT = 1.0
    STATEMENT_TIMEOUT_MS = 1000
    OPERATION_DEADLINE = 1.8
    READY_TIMEOUT = 0.5

    def __init__(self, conninfo: str) -> None:
        self._conninfo = make_conninfo(
            conninfo,
            options=f"-c statement_timeout={self.STATEMENT_TIMEOUT_MS} -c TimeZone=UTC",
            connect_timeout=2,
        )
        self._schema_ready = False

    async def _connect(self) -> psycopg.AsyncConnection[Any]:
        async with asyncio.timeout(self.CONNECT_TIMEOUT):
            return await psycopg.AsyncConnection.connect(self._conninfo)

    @staticmethod
    def _unavailable(exc: BaseException) -> DatabaseUnavailable:
        logger.warning("db_unavailable", error=type(exc).__name__)
        return DatabaseUnavailable("database unavailable")

    async def _create_schema(self, conn: psycopg.AsyncConnection[Any]) -> None:
        async with conn.transaction():
            await conn.execute(_LOCK_SQL)
            await conn.execute(_CREATE_TABLE_SQL)
            await conn.execute(_CREATE_INDEX_SQL)
        self._schema_ready = True

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[psycopg.AsyncConnection[Any]]:
        try:
            async with asyncio.timeout(self.OPERATION_DEADLINE):
                conn = await self._connect()
                try:
                    if not self._schema_ready:
                        await self._create_schema(conn)
                    async with conn.transaction():
                        yield conn
                finally:
                    await conn.close()
        except _MAPPED_ERRORS as exc:
            raise self._unavailable(exc) from exc

    async def ensure_schema(self) -> None:
        try:
            async with asyncio.timeout(self.OPERATION_DEADLINE):
                conn = await self._connect()
                try:
                    await self._create_schema(conn)
                finally:
                    await conn.close()
        except _MAPPED_ERRORS as exc:
            raise self._unavailable(exc) from exc

    async def ping(self) -> bool:
        try:
            async with asyncio.timeout(self.READY_TIMEOUT):
                conn = await psycopg.AsyncConnection.connect(self._conninfo)
                try:
                    await conn.execute(_PING_SQL)
                finally:
                    await conn.close()
        except _MAPPED_ERRORS as exc:
            self._unavailable(exc)
            return False
        return True


_database: Database | None = None


def get_database() -> Database:
    global _database
    if _database is None:
        _database = Database(_conninfo_from_env())
    return _database


def reset_database() -> None:
    global _database
    _database = None
