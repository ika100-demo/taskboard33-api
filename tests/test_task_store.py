"""Unit tests for the task models and the Postgres-backed store (domain layer)."""

import asyncio
import socket
import time
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

import pytest
from conftest import run_sql
from pydantic import ValidationError

from taskboard33_api.db import Database, DatabaseUnavailable
from taskboard33_api.tasks.models import TaskCreate
from taskboard33_api.tasks.store import TaskStore


def _error_locs(exc: ValidationError) -> list[tuple[str | int, ...]]:
    return [tuple(e["loc"]) for e in exc.errors()]


@pytest.mark.parametrize("title", ["", "   ", "\t\n", "x" * 201, "  " + "x" * 201 + "  "])
def test_invalid_title_text_rejected_on_title(title: str) -> None:
    with pytest.raises(ValidationError) as info:
        TaskCreate(title=title)
    assert ("title",) in _error_locs(info.value)


@pytest.mark.parametrize("title", [123, True, ["a"], None])
def test_non_string_title_rejected_on_title(title: Any) -> None:
    with pytest.raises(ValidationError) as info:
        TaskCreate(title=title)
    assert ("title",) in _error_locs(info.value)


def test_missing_title_rejected() -> None:
    with pytest.raises(ValidationError) as info:
        TaskCreate.model_validate({})
    assert ("title",) in _error_locs(info.value)


def test_title_is_trimmed() -> None:
    assert TaskCreate(title="  Buy milk \n").title == "Buy milk"


def test_title_boundaries_accepted() -> None:
    assert TaskCreate(title="x").title == "x"
    assert len(TaskCreate(title="x" * 200).title) == 200
    assert len(TaskCreate(title="  " + "x" * 200 + "  ").title) == 200


@pytest.mark.parametrize(
    "value",
    [
        "2026-02-30",
        "24.12.2026",
        "2026-12-24T10:00:00",
        "2026-12-24T00:00:00",
        1767139200,
        "",
        True,
        20261224,
        ["x"],
    ],
)
def test_invalid_due_date_rejected_on_due_date(value: Any) -> None:
    with pytest.raises(ValidationError) as info:
        TaskCreate(title="t", due_date=value)
    assert ("due_date",) in _error_locs(info.value)


def test_valid_due_date_parsed() -> None:
    assert TaskCreate(title="t", due_date="2026-12-24").due_date == date(2026, 12, 24)  # type: ignore[arg-type]


def test_past_due_date_allowed() -> None:
    assert TaskCreate(title="t", due_date="1999-01-01").due_date == date(1999, 1, 1)  # type: ignore[arg-type]


def test_absent_and_null_due_date_mean_none() -> None:
    assert TaskCreate(title="t").due_date is None
    assert TaskCreate(title="t", due_date=None).due_date is None


def test_extra_fields_ignored() -> None:
    created = TaskCreate.model_validate({"title": "t", "id": "x", "created_at": "nope", "foo": 1})
    assert created.title == "t"
    assert not hasattr(created, "id")


@pytest.mark.parametrize(
    ("data", "rule"),
    [
        ({"title": "   "}, "title-min"),
        ({"title": "x" * 201}, "title-max"),
        ({"title": "t", "due_date": "2026-02-30"}, "due-date-format"),
    ],
)
def test_custom_error_types_carry_the_rule(data: dict[str, Any], rule: str) -> None:
    with pytest.raises(ValidationError) as info:
        TaskCreate.model_validate(data)
    assert [e["type"] for e in info.value.errors()] == [rule]


def _closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def test_empty_store_lists_nothing(database_url: str) -> None:
    assert await TaskStore(Database(database_url)).list() == []


async def test_add_returns_task_with_generated_fields(database_url: str) -> None:
    store = TaskStore(Database(database_url))
    task = await store.add(TaskCreate(title="Buy milk", due_date="2026-12-24"))  # type: ignore[arg-type]
    assert UUID(task.id).version == 4
    assert task.title == "Buy milk"
    assert task.due_date == date(2026, 12, 24)
    assert task.created_at.utcoffset() == UTC.utcoffset(None)


async def test_round_trip_keeps_id_and_created_at_with_z(database_url: str) -> None:
    store = TaskStore(Database(database_url))
    added = await store.add(TaskCreate(title="t", due_date="2026-12-24"))  # type: ignore[arg-type]
    (listed,) = await store.list()
    assert listed == added
    dumped = listed.model_dump(mode="json")
    assert dumped["id"] == added.id
    assert dumped["created_at"].endswith("Z")
    assert dumped["due_date"] == "2026-12-24"
    other = await store.add(TaskCreate(title="u"))
    assert other.model_dump(mode="json")["due_date"] is None


async def test_list_orders_by_created_at_then_id(database_url: str) -> None:
    ts = datetime(2026, 1, 1, tzinfo=UTC)
    rows = [
        ("00000000-0000-4000-8000-000000000002", "b", ts),
        ("00000000-0000-4000-8000-000000000001", "a", ts),
        ("00000000-0000-4000-8000-000000000003", "early", datetime(2025, 1, 1, tzinfo=UTC)),
    ]
    for task_id, title, created in rows:
        run_sql(
            database_url,
            "INSERT INTO tasks (id, title, created_at) VALUES "  # noqa: S608
            f"('{task_id}', '{title}', '{created.isoformat()}')",
        )
    listed = await TaskStore(Database(database_url)).list()
    assert [t.title for t in listed] == ["early", "a", "b"]


async def test_ids_are_unique(database_url: str) -> None:
    store = TaskStore(Database(database_url))
    ids = {(await store.add(TaskCreate(title="same"))).id for _ in range(10)}
    assert len(ids) == 10


async def test_closed_port_maps_to_database_unavailable_quickly() -> None:
    db = Database(f"postgresql://u:p@127.0.0.1:{_closed_port()}/db")
    started = time.monotonic()
    with pytest.raises(DatabaseUnavailable):
        await TaskStore(db).list()
    assert time.monotonic() - started < 2


async def test_ping_false_when_unreachable_true_when_reachable(database_url: str) -> None:
    assert await Database(f"postgresql://u:p@127.0.0.1:{_closed_port()}/db").ping() is False
    assert await Database(database_url).ping() is True


async def test_ensure_schema_twice_and_concurrently(database_url: str) -> None:
    db = Database(database_url)
    await db.ensure_schema()
    await db.ensure_schema()
    await asyncio.gather(*(Database(database_url).ensure_schema() for _ in range(5)))
