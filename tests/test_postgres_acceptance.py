"""Acceptance tests for spec 002 (tasks in Postgres, 503 while the database is unreachable)."""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from conftest import TcpProxy, run_sql
from fastapi.testclient import TestClient

from taskboard33_api.main import app

FIELDS = {"id", "title", "due_date", "created_at"}
MAX_SECONDS = 2.0


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextlib.contextmanager
def api_process(database_url: str) -> Iterator[str]:
    """A separate API process (uvicorn) on a free port; yields its base URL."""
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "DATABASE_URL": database_url}
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "taskboard33_api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            if proc.poll() is not None:
                raise AssertionError(f"API process exited with {proc.returncode}")
            try:
                if httpx.get(base + "/ready", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() > deadline:
                raise AssertionError("API process did not become ready within 30 s")
            time.sleep(0.2)
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _assert_503(response: httpx.Response | Any, started: float) -> None:
    elapsed = time.monotonic() - started
    assert response.status_code == 503
    assert elapsed < MAX_SECONDS
    body = response.json()
    assert set(body) == {"detail"}
    assert isinstance(body["detail"], str) and body["detail"].strip()


def test_schema_created_at_startup_on_empty_database(database_url: str) -> None:  # AC-002.1
    from taskboard33_api.db import reset_database

    run_sql(database_url, "DROP TABLE IF EXISTS tasks")
    reset_database()
    with TestClient(app) as started:  # runs the lifespan
        assert run_sql(database_url, "SELECT to_regclass('public.tasks')")[0][0] is not None
        ready = started.get("/ready")
        assert ready.status_code == 200
        listed = started.get("/tasks")
        assert listed.status_code == 200
        assert listed.json() == []


def test_tasks_survive_a_restart(database_url: str) -> None:  # AC-002.2
    with api_process(database_url) as first:
        created = [
            httpx.post(first + "/tasks", json={"title": title, "due_date": due}, timeout=5).json()
            for title, due in (("A", "2026-01-01"), ("B", None), ("C", "2027-02-03"))
        ]
    # the first process is gone; a new one starts on the same database
    with api_process(database_url) as second:
        response = httpx.get(second + "/tasks", timeout=5)
    assert response.status_code == 200
    listed = response.json()
    assert [t["title"] for t in listed] == ["A", "B", "C"]
    assert listed == created
    assert all(set(t) == FIELDS for t in listed)


def test_two_processes_share_tasks(database_url: str) -> None:  # AC-002.3
    with api_process(database_url) as one, api_process(database_url) as two:
        created = httpx.post(one + "/tasks", json={"title": "shared", "due_date": "2026-12-24"})
        assert created.status_code == 201
        listed = httpx.get(two + "/tasks", timeout=5)
        assert listed.status_code == 200
        assert listed.json() == [created.json()]
        # and the other way round
        other = httpx.post(two + "/tasks", json={"title": "back"}, timeout=5).json()
        assert httpx.get(one + "/tasks", timeout=5).json() == [created.json(), other]


@pytest.mark.parametrize("mode", ["refuse", "blackhole"])
def test_get_tasks_503_when_database_unreachable(  # AC-002.4
    tcp_proxy: TcpProxy, mode: str
) -> None:
    tcp_proxy.off(mode)
    with TestClient(app) as unreachable:  # the app also starts while the database is down
        started = time.monotonic()
        response = unreachable.get("/tasks")
        _assert_503(response, started)


@pytest.mark.parametrize("mode", ["refuse", "blackhole"])
def test_post_tasks_503_and_nothing_stored(tcp_proxy: TcpProxy, mode: str) -> None:  # AC-002.5
    with TestClient(app) as running:
        assert running.get("/tasks").json() == []
        tcp_proxy.off(mode)
        started = time.monotonic()
        response = running.post("/tasks", json={"title": "lost", "due_date": "2026-12-24"})
        _assert_503(response, started)
        tcp_proxy.on()  # no restart, no reset
        listed = running.get("/tasks")
        assert listed.status_code == 200
        assert listed.json() == []


@pytest.mark.parametrize("mode", ["refuse", "blackhole"])
def test_ready_503_health_200_while_down(tcp_proxy: TcpProxy, mode: str) -> None:  # AC-002.6
    tcp_proxy.off(mode)
    with TestClient(app) as running:
        assert running.get("/ready").status_code == 503
        assert running.get("/health").status_code == 200


def test_recovers_without_restart(tcp_proxy: TcpProxy) -> None:  # AC-002.6
    with TestClient(app) as running:
        assert running.get("/ready").status_code == 200
        tcp_proxy.off("refuse")
        assert running.get("/ready").status_code == 503
        assert running.get("/tasks").status_code == 503
        assert running.get("/health").status_code == 200
        tcp_proxy.on()  # the database is back; the process is not restarted
        assert running.get("/ready").status_code == 200
        assert running.get("/health").status_code == 200
        assert running.get("/tasks").status_code == 200
        created = running.post("/tasks", json={"title": "after outage"})
        assert created.status_code == 201
        assert running.get("/tasks").json() == [created.json()]


@pytest.mark.parametrize(
    ("payload", "rule"),
    [
        ({}, "title-required"),
        ({"due_date": "2026-12-24"}, "title-required"),
        ({"title": None}, "title-required"),
        ({"title": ""}, "title-min"),
        ({"title": "   "}, "title-min"),
        ({"title": "\t\n "}, "title-min"),
        ({"title": "x" * 201}, "title-max"),
        ({"title": "  " + "x" * 201 + "  "}, "title-max"),
    ],
)
def test_invalid_title_422_with_rule(  # AC-002.7
    client: TestClient, payload: dict[str, Any], rule: str
) -> None:
    response = client.post("/tasks", json=payload)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, list) and detail
    for entry in detail:
        assert entry["loc"] == ["body", "title"]
        assert isinstance(entry["msg"], str) and entry["msg"]
        assert entry["rule"] == rule
    assert client.get("/tasks").json() == []
