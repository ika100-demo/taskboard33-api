---
spec_id: 002-keep-tasks-in-postgres-and-answer-503
shape: service-python
spec_hash: 5cb5300a3a15
summary: Tasks stored in Postgres (async psycopg 3, schema at startup), 503 and /ready 503 while the database is unreachable, contract rule ids on 422
tasks:
  - id: t1
    title: Add psycopg and the Database layer with deadlines, schema and ping
    files: [pyproject.toml, uv.lock, src/taskboard33_api/db.py, docs/env-vars.md]
    covers: [AC-002.1, AC-002.4, AC-002.5, AC-002.6]
    parallel_safe: true
    depends_on: []
    done: true
  - id: t2
    title: Tag 422 entries with contract rule ids
    files: [src/taskboard33_api/tasks/models.py, src/taskboard33_api/tasks/errors.py]
    covers: [AC-002.7]
    parallel_safe: true
    depends_on: []
    done: true
  - id: t3
    title: Store tasks in Postgres and wire lifespan, /ready and error handlers
    files: [src/taskboard33_api/tasks/store.py, src/taskboard33_api/tasks/router.py, src/taskboard33_api/tasks/__init__.py, src/taskboard33_api/main.py, tests/test_task_store.py]
    covers: [AC-002.1, AC-002.2, AC-002.3, AC-002.4, AC-002.5, AC-002.6, AC-002.7]
    parallel_safe: false
    depends_on: [t1, t2]
    done: true
---

# Plan — 002 Keep tasks in Postgres and answer 503 while the database is unreachable

Design and contract: [design.md](design.md). The `postgres` resource (`DATABASE_URL`, `PG*`) and 2 replicas in dev come from the system plan's gitops part. There is no gitops task here.

## t1 — Add psycopg and the Database layer with deadlines, schema and ping

**Files:** pyproject.toml, uv.lock, src/taskboard33_api/db.py, docs/env-vars.md
**Covers:** AC-002.1, AC-002.4, AC-002.5, AC-002.6
**Goal:** one module that owns every contact with Postgres. It makes connections with hard deadlines, creates the schema idempotently, runs the readiness ping, and maps every outage to `DatabaseUnavailable`.

**Implementation notes:**
- `pyproject.toml`: runtime `psycopg[binary]>=3.2`; dev extra `testcontainers[postgres]>=4.8`. Refresh `uv.lock` through `devbox run` (the init hook runs `uv sync`), never `uv add` or `pip`.
- `db.py`: `Database`, `DatabaseUnavailable`, `get_database()`, `reset_database()` exactly as in design.md "Interfaces"; the constants `CONNECT_TIMEOUT=1.0`, `STATEMENT_TIMEOUT_MS=1000`, `OPERATION_DEADLINE=1.8`, `READY_TIMEOUT=0.5`.
- Conninfo: `os.environ.get("DATABASE_URL", "")`; normalize a `postgresql+<driver>://` prefix to `postgresql://`; add `options="-c statement_timeout=1000 -c TimeZone=UTC"` and libpq `connect_timeout=2` (fallback only) with `psycopg.conninfo.make_conninfo`.
- `transaction()`: `async with asyncio.timeout(OPERATION_DEADLINE)` around everything. Inside it: `asyncio.timeout(CONNECT_TIMEOUT)` around `AsyncConnection.connect`, then `ensure_schema` on this connection if the instance flag is unset, then `async with conn.transaction()`, yield, always close.
- Map `psycopg.OperationalError`, `psycopg.InterfaceError`, `TimeoutError` and `OSError` to `DatabaseUnavailable` (chained), with a structlog warning `db_unavailable` and `error=<class name>`. Never log the conninfo.
- `ensure_schema()`: one transaction with `SELECT pg_advisory_xact_lock(<fixed bigint>)`, then the `CREATE TABLE IF NOT EXISTS tasks` and `CREATE INDEX IF NOT EXISTS` of design.md "Data". Set the flag only after commit.
- `ping()`: connect + `SELECT 1` under one `asyncio.timeout(READY_TIMEOUT)`; returns `False` on any of the mapped errors and never raises.
- SQL lives in module constants with no string formatting, so bandit stays clean.
- `docs/env-vars.md`: a "Database" section with `DATABASE_URL` (required in deployments, provided by the system's `postgres` resource) and the `PG*` fallback when it is unset.

**Done when:** `devbox run quality` and `devbox run bandit` are clean (mypy strict, psycopg ships types), and `uv.lock` contains psycopg and testcontainers. The acceptance tests pass only after t3.

## t2 — Tag 422 entries with contract rule ids

**Files:** src/taskboard33_api/tasks/models.py, src/taskboard33_api/tasks/errors.py
**Covers:** AC-002.7
**Goal:** every `422` entry carries `rule` (and the fixed `msg`) from the table in design.md "Contract", so the web's form and the contract check can rely on it.

**Implementation notes:**
- `models.py`: the title after-validator raises `PydanticCustomError("title-min", ...)` when the stripped title is empty and `PydanticCustomError("title-max", ...)` when it is over 200. The due-date before-validator raises `PydanticCustomError("due-date-format", ...)`. Keep `StrictStr`, trimming and the accepted values unchanged.
- `errors.py`: `validation_exception_handler(request, exc: RequestValidationError) -> JSONResponse(422)`. For each `exc.errors()` entry, keep `type` and `loc`, drop `input`/`ctx`, and set `rule` and `msg` per the design table. `loc == ("body", "title")` with type `missing`/`string_type` → `title-required`; types `title-min`/`title-max`/`due-date-format` → the same id; `loc == ("body",)` → `title-required` with FastAPI's `msg`. Any other entry keeps FastAPI's `msg` and gets `rule` = its `type`.
- The response is passed through `jsonable_encoder`. This task does not register the handler; t3 does that in `main.py`.

**Done when:** `devbox run quality` is clean and the existing model checks in `tests/test_task_store.py` still pass (they assert on `loc` only).

## t3 — Store tasks in Postgres and wire lifespan, /ready and error handlers

**Files:** src/taskboard33_api/tasks/store.py, src/taskboard33_api/tasks/router.py, src/taskboard33_api/tasks/__init__.py, src/taskboard33_api/main.py, tests/test_task_store.py
**Covers:** AC-002.1, AC-002.2, AC-002.3, AC-002.4, AC-002.5, AC-002.6, AC-002.7
**Goal:** replace the in-memory store with the Postgres-backed `TaskStore`, and connect the app to t1 and t2. After this task every acceptance test of spec 002 and the contract check pass.

**Implementation notes:**
- `store.py`: remove the in-memory list and lock. `TaskStore(db)`: `add()` builds `id=str(uuid4())` and `created_at=datetime.now(UTC)`, INSERTs them inside `db.transaction()` and returns the `Task` built from exactly those values. `list()` does `SELECT id, title, due_date, created_at FROM tasks ORDER BY created_at, id` and maps rows with `str(id)` and `created_at.astimezone(UTC)`.
- `get_task_store(db: Annotated[Database, Depends(get_database)]) -> TaskStore`.
- `router.py`: `create_task` and `list_tasks` become `async def` and await the store; keep `status_code=201`, the response models and the `task_created` log event.
- `tasks/__init__.py`: update the docstring (no longer in-memory); keep the `router` re-export.
- `main.py`: add a `lifespan` that runs `await get_database().ensure_schema()` and, on `DatabaseUnavailable`, logs `schema_init_deferred` and continues. Register `RequestValidationError` → `tasks.errors.validation_exception_handler`, and `DatabaseUnavailable` → `JSONResponse(503, {"detail": "The database is unavailable. Try again later."})`.
- `/ready` becomes `async def ready(db: Annotated[Database, Depends(get_database)])`: `200 {"status": "ready"}` if `await db.ping()`, else `503 {"status": "unavailable"}`. `/health`, `/ping` and `/metrics` stay unchanged.
- `tests/test_task_store.py` (unit tests owned by this plan): keep the model tests, add one per `rule` type of t2, and replace the in-memory store tests with tests against the testers' test database fixture: order by `created_at, id`, round-trip of `id`/`created_at` with `Z`, `Database` mapping a closed port to `DatabaseUnavailable` in under 2 s, `ping()` returning `False`, and `ensure_schema()` running twice and concurrently without error.

**Done when:** the acceptance tests for AC-002.1 to AC-002.7, the contract check (`tests/test_contract.py`), spec 001's remaining acceptance tests and `tests/test_health.py` pass against the test database, and `devbox run ci` is green.
