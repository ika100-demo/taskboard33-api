"""Request and response models for tasks."""

import re
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, StrictStr, field_validator
from pydantic_core import PydanticCustomError

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TITLE_MAX = 200


class TaskCreate(BaseModel):
    """Body of POST /tasks. Unknown fields are ignored."""

    title: StrictStr
    due_date: date | None = None

    @field_validator("title", mode="after")
    @classmethod
    def _strip_and_check_title(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise PydanticCustomError("title-min", "title must not be empty after trimming")
        if len(stripped) > _TITLE_MAX:
            raise PydanticCustomError("title-max", "title must be at most 200 characters")
        return stripped

    @field_validator("due_date", mode="before")
    @classmethod
    def _check_due_date(cls, value: Any) -> date | None:
        if value is None:
            return None
        if isinstance(value, str) and _DATE_RE.match(value):
            try:
                return date.fromisoformat(value)
            except ValueError:
                pass
        raise PydanticCustomError("due-date-format", "due_date must be a YYYY-MM-DD date or null")


class Task(BaseModel):
    """A stored task; `created_at` is tz-aware UTC and serialized with a Z suffix."""

    id: str
    title: str
    due_date: date | None
    created_at: datetime
