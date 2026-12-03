"""HTTP routes for creating and listing tasks."""

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends

from taskboard33_api.tasks.models import Task, TaskCreate
from taskboard33_api.tasks.store import TaskStore, get_task_store

router = APIRouter(tags=["tasks"])
logger = structlog.get_logger(__name__)

StoreDep = Annotated[TaskStore, Depends(get_task_store)]


@router.post("/tasks", status_code=201, response_model=Task)
async def create_task(body: TaskCreate, store: StoreDep) -> Task:
    """Create a task in the database."""
    task = await store.add(body)
    logger.info("task_created", task_id=task.id)
    return task


@router.get("/tasks", response_model=list[Task])
async def list_tasks(store: StoreDep) -> list[Task]:
    """List all tasks in creation order."""
    return await store.list()
