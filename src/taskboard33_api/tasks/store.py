"""Task store backed by Postgres."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

from fastapi import Depends

from taskboard33_api.db import Database, get_database
from taskboard33_api.tasks.models import Task, TaskCreate

_INSERT_SQL = "INSERT INTO tasks (id, title, due_date, created_at) VALUES (%s, %s, %s, %s)"
_LIST_SQL = "SELECT id, title, due_date, created_at FROM tasks ORDER BY created_at, id"


class TaskStore:
    """Keeps tasks in the `tasks` table; creation order is `created_at`, then `id`."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def add(self, data: TaskCreate) -> Task:
        task_id = str(uuid4())
        created_at = datetime.now(UTC)
        async with self._db.transaction() as conn:
            await conn.execute(_INSERT_SQL, (task_id, data.title, data.due_date, created_at))
        return Task(id=task_id, title=data.title, due_date=data.due_date, created_at=created_at)

    async def list(self) -> list[Task]:
        async with self._db.transaction() as conn:
            cursor = await conn.execute(_LIST_SQL)
            rows = await cursor.fetchall()
        return [
            Task(
                id=str(row[0]),
                title=row[1],
                due_date=row[2],
                created_at=row[3].astimezone(UTC),
            )
            for row in rows
        ]


def get_task_store(db: Annotated[Database, Depends(get_database)]) -> TaskStore:
    return TaskStore(db)
