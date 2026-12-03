"""Acceptance tests for spec 001 (create and list tasks, in memory)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

# every test runs against a fresh, isolated TaskStore (design.md test hook)
pytestmark = pytest.mark.usefixtures("task_store")

FIELDS = {"id", "title", "due_date", "created_at"}


def _locs(response: Any) -> list[list[Any]]:
    return [entry["loc"] for entry in response.json()["detail"]]


def test_create_task_returns_201_with_contract_shape(client: TestClient) -> None:  # AC-001.1
    response = client.post("/tasks", json={"title": "Buy milk", "due_date": "2026-12-24"})
    assert response.status_code == 201
    body = response.json()
    assert set(body) == FIELDS
    assert isinstance(body["id"], str) and body["id"]
    assert body["title"] == "Buy milk"
    assert body["due_date"] == "2026-12-24"
    assert body["created_at"].endswith("Z")
    created = datetime.fromisoformat(body["created_at"].removesuffix("Z") + "+00:00")
    assert abs(datetime.now(UTC) - created) < timedelta(minutes=5)


def test_task_ids_are_unique(client: TestClient) -> None:  # AC-001.1
    ids = {client.post("/tasks", json={"title": "same"}).json()["id"] for _ in range(5)}
    assert len(ids) == 5


@pytest.mark.parametrize(
    "payload",
    [{"title": "Call Anna"}, {"title": "Call Anna", "due_date": None}],
)
def test_due_date_absent_or_null(client: TestClient, payload: dict[str, Any]) -> None:  # AC-001.2
    response = client.post("/tasks", json=payload)
    assert response.status_code == 201
    body = response.json()
    assert "due_date" in body
    assert body["due_date"] is None


def test_list_in_creation_order(client: TestClient) -> None:  # AC-001.3
    created = [
        client.post("/tasks", json={"title": title, "due_date": due}).json()
        for title, due in (("A", "2026-01-01"), ("B", None), ("C", "2027-02-03"))
    ]
    response = client.get("/tasks")
    assert response.status_code == 200
    listed = response.json()
    assert listed == created
    assert [t["title"] for t in listed] == ["A", "B", "C"]


def test_list_is_empty_without_tasks(client: TestClient) -> None:  # AC-001.3
    response = client.get("/tasks")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"due_date": "2026-12-24"},
        {"title": None},
        {"title": 123},
        {"title": True},
        {"title": ["x"]},
        {"title": ""},
        {"title": "   "},
        {"title": "\t\n "},
        {"title": "x" * 201},
        {"title": "  " + "x" * 201 + "  "},
    ],
)
def test_invalid_title_gives_422(client: TestClient, payload: dict[str, Any]) -> None:  # AC-001.4
    response = client.post("/tasks", json=payload)
    assert response.status_code == 422
    assert ["body", "title"] in _locs(response)
    assert client.get("/tasks").json() == []


def test_title_of_200_chars_after_trim_ok(client: TestClient) -> None:  # AC-001.4
    response = client.post("/tasks", json={"title": "  " + "x" * 200 + "  "})
    assert response.status_code == 201
    assert response.json()["title"] == "x" * 200


@pytest.mark.parametrize(
    "due",
    [
        "24.12.2026",
        "2026-02-30",
        "2026-12-24T10:00:00",
        "2026-13-01",
        "",
        20261224,
        1.5,
        True,
        ["2026-12-24"],
    ],
)
def test_invalid_due_date_gives_422(client: TestClient, due: Any) -> None:  # AC-001.5
    response = client.post("/tasks", json={"title": "Buy milk", "due_date": due})
    assert response.status_code == 422
    assert ["body", "due_date"] in _locs(response)
    assert client.get("/tasks").json() == []


def test_past_due_date_is_accepted(client: TestClient) -> None:  # AC-001.5
    response = client.post("/tasks", json={"title": "Overdue", "due_date": "2000-01-01"})
    assert response.status_code == 201
    assert response.json()["due_date"] == "2000-01-01"


def test_title_is_trimmed(client: TestClient) -> None:  # AC-001.6
    response = client.post("/tasks", json={"title": "  Buy milk  "})
    assert response.status_code == 201
    assert response.json()["title"] == "Buy milk"
    assert [t["title"] for t in client.get("/tasks").json()] == ["Buy milk"]


def test_restart_starts_with_empty_list(client: TestClient) -> None:  # AC-001.7
    import importlib  # noqa: I001

    from taskboard33_api.tasks import store as store_module

    from taskboard33_api.main import app

    app.dependency_overrides.clear()  # use the real, process-wide store
    try:
        assert client.post("/tasks", json={"title": "before restart"}).status_code == 201
        assert len(client.get("/tasks").json()) == 1

        importlib.reload(store_module)  # a restart: the module-level store is created anew
        response = client.get("/tasks")
        assert response.status_code == 200
        assert response.json() == []
    finally:
        importlib.reload(store_module)  # leave a fresh, empty real store behind
