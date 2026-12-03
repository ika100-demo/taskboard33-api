"""Thread-safe in-memory task store; a restart starts empty."""

import threading
from datetime import UTC, datetime
from uuid import uuid4

from taskboard33_api.tasks.models import Task, TaskCreate


class TaskStore:
    """Keeps tasks in process memory in creation order."""

    def __init__(self) -> None:
        self._tasks: list[Task] = []
        self._lock = threading.Lock()

    def add(self, data: TaskCreate) -> Task:
        with self._lock:
            task = Task(
                id=str(uuid4()),
                title=data.title,
                due_date=data.due_date,
                created_at=datetime.now(UTC),
            )
            self._tasks.append(task)
            return task

    def list(self) -> list[Task]:
        with self._lock:
            return list(self._tasks)


_store = TaskStore()


def get_task_store() -> TaskStore:
    return _store
