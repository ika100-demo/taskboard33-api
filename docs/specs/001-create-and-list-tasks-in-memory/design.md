# Design — 001 Create and list tasks (in memory)

## Decisions

- Tasks live in one process-wide `TaskStore` (a list guarded by a `threading.Lock`), created when `taskboard33_api.tasks.store` is imported; nothing is read from disk or environment, so a restart starts empty (AC-001.7). The lock is needed because FastAPI runs sync endpoints in a thread pool.
- Endpoints get the store through the FastAPI dependency `get_task_store()`, never by importing the global directly, so tests can swap in a fresh store per test (isolation for AC-001.3 "exactly three tasks", and a simulated restart for AC-001.7).
- Validation errors use FastAPI's default `422` body (spec A5); no custom error handler, no problem+json.
- `due_date` is checked by a `mode="before"` validator (string matching `^\d{4}-\d{2}-\d{2}$`, then `date.fromisoformat`) instead of Pydantic's lax `date` parsing, because lax mode accepts integers (Unix timestamps) and `"2026-12-24T00:00:00"`, which AC-001.5 rejects.
- `title` is `StrictStr` (numbers, booleans, lists are rejected, not coerced), stripped, then length-checked 1..200 (AC-001.4, AC-001.6).
- One replica and one worker (spec note): the image already starts `uvicorn` without `--workers` (one worker); keeping the gitops entry at one replica is listed as a human step in the plan rather than a gitops task, because nothing in this repo changes the entry and the template default is one replica.
- No ADR: the in-memory store is explicitly temporary (spec non-goals) and every choice above is local to this feature.

## Modules

| Module | Responsibility | New / changed |
|---|---|---|
| `src/taskboard33_api/tasks/__init__.py` | package marker, re-exports `router` | new |
| `src/taskboard33_api/tasks/models.py` | `TaskCreate` (request), `Task` (response) Pydantic models and their validators | new |
| `src/taskboard33_api/tasks/store.py` | `TaskStore` (thread-safe in-memory list), module-level instance, `get_task_store()` | new |
| `src/taskboard33_api/tasks/router.py` | `APIRouter` with `POST /tasks`, `GET /tasks` | new |
| `src/taskboard33_api/main.py` | `app.include_router(tasks.router)` | changed |

Interfaces (signatures, not code):

```python
# models.py
class TaskCreate(BaseModel):            # extra fields are ignored (Pydantic default)
    title: StrictStr                    # validator: strip(); 1 <= len <= 200 else ValueError
    due_date: date | None = None        # before-validator: None passes; str must match
                                        # ^\d{4}-\d{2}-\d{2}$ and date.fromisoformat() must succeed;
                                        # any other type or form -> ValueError

class Task(BaseModel):
    id: str
    title: str
    due_date: date | None               # serialized "YYYY-MM-DD" or null
    created_at: datetime                # tz-aware UTC, serialized ISO 8601 with "Z"

# store.py
class TaskStore:
    def add(self, data: TaskCreate) -> Task: ...   # id = str(uuid4()), created_at = datetime.now(UTC)
    def list(self) -> list[Task]: ...              # copy, insertion order (oldest first)

def get_task_store() -> TaskStore: ...             # returns the module-level instance
```

Test hook (for the testers' fixture in `tests/conftest.py`):

```python
store = TaskStore()
app.dependency_overrides[get_task_store] = lambda: store   # one store per test, not per request
yield
app.dependency_overrides.clear()
```

## Contract

No authentication on either endpoint (spec non-goals). Request and response bodies are `application/json`.

### `POST /tasks`

Request body:

| Field | Type | Rule |
|---|---|---|
| `title` | string, required | trimmed of leading/trailing whitespace; 1..200 characters after trimming (AC-001.4, AC-001.6) |
| `due_date` | string `YYYY-MM-DD` or `null`, optional | a real calendar date; past dates allowed; absent and `null` both mean no due date (AC-001.2, AC-001.5) |

Unknown fields are ignored. A client-sent `id` or `created_at` is ignored (A6).

`201 Created`, body: one task

```json
{"id": "3f0c9a8e-5b2d-4e7a-9c11-2a6f4d8b7e10", "title": "Buy milk", "due_date": "2026-12-24", "created_at": "2026-12-03T10:15:30.123456Z"}
```

- `id`: string, UUID4 in canonical form, unique among all tasks (AC-001.1).
- `title`: the trimmed title.
- `due_date`: `"YYYY-MM-DD"` or `null`.
- `created_at`: ISO 8601 UTC timestamp ending in `Z` (microseconds may be present).

`422 Unprocessable Entity` on invalid input (AC-001.4, AC-001.5), FastAPI's default body; no task is stored:

```json
{"detail": [{"type": "string_too_long", "loc": ["body", "title"], "msg": "...", "input": "..."}]}
```

- `detail` is an array with one entry per failing field; the entry for an invalid field has `loc == ["body", "<field>"]` (`"title"` or `"due_date"`). Tests assert on `loc`, not on `type` or `msg`.
- A missing or non-object body also answers `422` (`loc` starts with `"body"`).

### `GET /tasks`

`200 OK`, body: JSON array of task objects (same shape as above), all tasks of this process in creation order, oldest first; `[]` when none (AC-001.3, AC-001.7). No query parameters, no pagination.

### Smoke checks

- AC-001.1: `POST /tasks` with title `smoke-<uuid4>` answers `201` with the contract shape; `@pytest.mark.smoke` + `@pytest.mark.writes` (dev only).
- AC-001.3: read-only `GET /tasks` answers `200` with a JSON array; `@pytest.mark.smoke` only, so staging and prod keep a read-only check.

## Data

In memory only: `TaskStore._tasks: list[Task]`, `TaskStore._lock: threading.Lock`. No database, no migration, no new dependency.
