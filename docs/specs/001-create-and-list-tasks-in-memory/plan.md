---
spec_id: 001-create-and-list-tasks-in-memory
shape: service-python
spec_hash: ee46a4415215
summary: In-memory task store with POST /tasks and GET /tasks
tasks:
  - id: t1
    title: Add task models and thread-safe in-memory TaskStore
    files: [src/taskboard33_api/tasks/__init__.py, src/taskboard33_api/tasks/models.py, src/taskboard33_api/tasks/store.py, tests/test_task_store.py]
    covers: [AC-001.1, AC-001.2, AC-001.3, AC-001.4, AC-001.5, AC-001.6, AC-001.7]
    parallel_safe: true
    depends_on: []
    done: true
  - id: t2
    title: Expose POST /tasks and GET /tasks and wire the router into the app
    files: [src/taskboard33_api/tasks/router.py, src/taskboard33_api/tasks/__init__.py, src/taskboard33_api/main.py]
    covers: [AC-001.1, AC-001.2, AC-001.3, AC-001.4, AC-001.5, AC-001.6, AC-001.7]
    parallel_safe: false
    depends_on: [t1]
    done: true
human_steps:
  - Keep the taskboard33-api entry in ika100-demo/taskboard33-gitops system.yaml at one replica while spec 001 holds; tasks are kept per process, so more replicas would show different lists.
---

# Plan — 001 Create and list tasks (in memory)

Design and contract: [design.md](design.md).

## t1 — Add task models and thread-safe in-memory TaskStore

**Files:** src/taskboard33_api/tasks/__init__.py, src/taskboard33_api/tasks/models.py, src/taskboard33_api/tasks/store.py, tests/test_task_store.py
**Covers:** AC-001.1, AC-001.2, AC-001.3, AC-001.4, AC-001.5, AC-001.6, AC-001.7
**Goal:** the domain layer: request/response models with the exact validation rules of the contract, and a store that keeps tasks in process memory in creation order.

**Implementation notes:**
- `models.py`: `TaskCreate` and `Task` exactly as in design.md "Interfaces". `title: StrictStr` with an after-validator that strips and enforces 1..200 characters; error raised on the `title` field.
- `due_date`: a `mode="before"` validator; `None` passes, a `str` must match `^\d{4}-\d{2}-\d{2}$` and `date.fromisoformat` must succeed (rejects `"2026-02-30"`); anything else (int, `"24.12.2026"`, `"2026-12-24T10:00:00"`) raises on the `due_date` field.
- `Task.created_at` is tz-aware UTC and serializes with a `Z` suffix; `due_date` serializes as `"YYYY-MM-DD"` or `null`.
- `store.py`: `TaskStore` with `_tasks: list[Task]` and `_lock: threading.Lock`; `add()` builds `Task(id=str(uuid4()), created_at=datetime.now(UTC), ...)` under the lock; `list()` returns a copy under the lock.
- Module-level `_store = TaskStore()` and `get_task_store() -> TaskStore` returning it; nothing read from disk or env.
- `tasks/__init__.py`: package docstring only in this task (t2 adds the `router` re-export).
- `tests/test_task_store.py`: unit tests for the validators (each invalid example of AC-001.4/AC-001.5, trimming, null/absent due date) and the store (order, unique ids, fresh store is empty, list returns a copy).

**Done when:** `tests/test_task_store.py` passes, `devbox run quality` is clean (mypy strict).

## t2 — Expose POST /tasks and GET /tasks and wire the router into the app

**Files:** src/taskboard33_api/tasks/router.py, src/taskboard33_api/tasks/__init__.py, src/taskboard33_api/main.py
**Covers:** AC-001.1, AC-001.2, AC-001.3, AC-001.4, AC-001.5, AC-001.6, AC-001.7
**Goal:** the HTTP contract of design.md on top of t1's store.

**Implementation notes:**
- `router.py`: `router = APIRouter(tags=["tasks"])`.
- `POST /tasks`: `status_code=201`, `response_model=Task`, body `TaskCreate`, store via `Depends(get_task_store)`; returns `store.add(body)`.
- `GET /tasks`: `response_model=list[Task]`, store via `Depends(get_task_store)`; returns `store.list()`.
- Sync (`def`) handlers; no auth dependency; no custom exception handler (FastAPI's default 422 body is the contract).
- `tasks/__init__.py`: re-export `router`.
- `main.py`: `app.include_router(tasks.router)` after the existing middleware setup; leave `/health`, `/ready`, `/ping`, `/metrics` unchanged.
- Log one structlog event `task_created` with `task_id` (no title, it is user content).

**Done when:** all acceptance tests for AC-001.1 to AC-001.7 pass (using the `get_task_store` override from design.md for isolation), existing tests still pass, `devbox run ci` is green.
