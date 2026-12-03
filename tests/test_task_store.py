"""Unit tests for the task models and the in-memory store (domain layer of spec 001)."""

from datetime import UTC, date
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from taskboard33_api.tasks.models import TaskCreate
from taskboard33_api.tasks.store import TaskStore, get_task_store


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


def test_fresh_store_is_empty() -> None:
    assert TaskStore().list() == []


def test_add_returns_task_with_generated_fields() -> None:
    task = TaskStore().add(TaskCreate(title="Buy milk", due_date="2026-12-24"))  # type: ignore[arg-type]
    assert UUID(task.id).version == 4
    assert str(UUID(task.id)) == task.id
    assert task.title == "Buy milk"
    assert task.due_date == date(2026, 12, 24)
    assert task.created_at.tzinfo is not None
    assert task.created_at.utcoffset() == UTC.utcoffset(None)


def test_created_at_serialized_with_z_and_due_date_iso() -> None:
    store = TaskStore()
    dumped = store.add(TaskCreate(title="t", due_date="2026-12-24")).model_dump(mode="json")  # type: ignore[arg-type]
    assert dumped["created_at"].endswith("Z")
    assert dumped["due_date"] == "2026-12-24"
    assert store.add(TaskCreate(title="u")).model_dump(mode="json")["due_date"] is None


def test_list_keeps_creation_order() -> None:
    store = TaskStore()
    added = [store.add(TaskCreate(title=f"task {i}")) for i in range(3)]
    assert [t.id for t in store.list()] == [t.id for t in added]
    assert [t.title for t in store.list()] == ["task 0", "task 1", "task 2"]


def test_ids_are_unique() -> None:
    store = TaskStore()
    ids = {store.add(TaskCreate(title="same")).id for _ in range(50)}
    assert len(ids) == 50


def test_list_returns_a_copy() -> None:
    store = TaskStore()
    store.add(TaskCreate(title="a"))
    snapshot = store.list()
    snapshot.clear()
    assert len(store.list()) == 1


def test_get_task_store_returns_module_instance() -> None:
    assert get_task_store() is get_task_store()
