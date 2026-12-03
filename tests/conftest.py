"""Shared pytest fixtures.

Tasks live in Postgres (spec 002). The test database is `TEST_DATABASE_URL` when set,
otherwise a session-scoped testcontainers Postgres (design.md, "Test hook").
"""

from __future__ import annotations

import contextlib
import os
import socket
import threading
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import pytest
from fastapi.testclient import TestClient

from taskboard33_api.main import app

# a test that goes through the app (or asks for the database) gets a clean database
_DB_FIXTURES = {"client", "contract_send", "contract_base", "database_url", "tcp_proxy"}


@pytest.fixture(scope="session")
def _postgres_url() -> Iterator[str]:
    """Plain `postgresql://` URL of the test database."""
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield url
        return
    # session fixtures are set up before function ones: import the production module first, so
    # that until it exists the failure is the missing behaviour, not a missing dev dependency
    import taskboard33_api.db  # noqa: F401, I001
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgres:16-alpine", driver=None) as container:
        yield container.get_connection_url()


def run_sql(url: str, statement: str) -> list[tuple[Any, ...]]:
    """Run one statement on the test database with a plain, short-lived connection."""
    import psycopg

    with psycopg.connect(url, autocommit=True) as conn:
        cursor = conn.execute(statement)  # type: ignore[call-overload]
        return cursor.fetchall() if cursor.description else []


@pytest.fixture(autouse=True)
def _clean_database(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Point the app at the test database, schema in place, no tasks."""
    if not _DB_FIXTURES & set(request.fixturenames):
        yield
        return
    from taskboard33_api.db import get_database, reset_database

    url = request.getfixturevalue("_postgres_url")
    monkeypatch.setenv("DATABASE_URL", url)
    reset_database()
    import asyncio

    asyncio.run(get_database().ensure_schema())
    run_sql(url, "TRUNCATE tasks")
    reset_database()
    yield
    reset_database()


@pytest.fixture()
def database_url(_postgres_url: str) -> str:
    """The direct URL of the (clean) test database."""
    return _postgres_url


@pytest.fixture()
def client() -> TestClient:
    """A TestClient for the FastAPI application."""
    return TestClient(app)


class TcpProxy:
    """A TCP proxy in front of Postgres that can be switched off and on again.

    Off in `refuse` mode: nothing listens, connections are refused.
    Off in `blackhole` mode: connections are accepted and never answered.
    """

    def __init__(self, upstream_host: str, upstream_port: int) -> None:
        self._upstream = (upstream_host, upstream_port)
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        self.port: int = probe.getsockname()[1]
        probe.close()
        self._listener: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._conns: list[socket.socket] = []
        self._lock = threading.Lock()
        self._mode = "on"

    def on(self) -> None:
        self.off_close()
        self._mode = "on"
        self._listen()

    def off(self, mode: str = "refuse") -> None:
        self.off_close()
        self._mode = mode
        if mode == "blackhole":
            self._listen()

    def off_close(self) -> None:
        with self._lock:
            listener, self._listener = self._listener, None
            conns, self._conns = self._conns, []
        if listener is not None:
            # on Linux close() alone does not wake a thread blocked in accept(), and the port
            # stays in LISTEN until it returns: shutdown() first wakes it (ENOTCONN on macOS)
            with contextlib.suppress(OSError):
                listener.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                listener.close()
            thread, self._thread = self._thread, None
            if thread is not None:
                thread.join(timeout=2)
        for conn in conns:
            with contextlib.suppress(OSError):
                conn.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                conn.close()

    def _listen(self) -> None:
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", self.port))
        listener.listen(64)
        with self._lock:
            self._listener = listener
        thread = threading.Thread(target=self._accept, args=(listener,), daemon=True)
        self._thread = thread
        thread.start()

    def _accept(self, listener: socket.socket) -> None:
        while True:
            try:
                downstream, _ = listener.accept()
            except OSError:
                return
            with self._lock:
                self._conns.append(downstream)
            if self._mode == "blackhole":
                continue  # hold the connection open, never answer
            try:
                upstream = socket.create_connection(self._upstream, timeout=2)
            except OSError:
                downstream.close()
                continue
            with self._lock:
                self._conns.append(upstream)
            for src, dst in ((downstream, upstream), (upstream, downstream)):
                threading.Thread(target=self._pipe, args=(src, dst), daemon=True).start()

    @staticmethod
    def _pipe(src: socket.socket, dst: socket.socket) -> None:
        try:
            while data := src.recv(65536):
                dst.sendall(data)
        except OSError:
            pass
        finally:
            for sock in (src, dst):
                with contextlib.suppress(OSError):
                    sock.close()


@pytest.fixture()
def tcp_proxy(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TcpProxy]:
    """A switchable proxy; DATABASE_URL points at it, the app's database handle is fresh.

    Tests must not call `reset_database()` after this: the same process has to recover by itself.
    """
    from taskboard33_api.db import reset_database

    parts = urlsplit(database_url)
    proxy = TcpProxy(parts.hostname or "127.0.0.1", parts.port or 5432)
    userinfo = parts.netloc.rpartition("@")[0]
    netloc = f"{userinfo}@127.0.0.1:{proxy.port}" if userinfo else f"127.0.0.1:{proxy.port}"
    monkeypatch.setenv("DATABASE_URL", urlunsplit(parts._replace(netloc=netloc)))
    reset_database()
    proxy.on()
    try:
        yield proxy
    finally:
        proxy.off_close()
        reset_database()
