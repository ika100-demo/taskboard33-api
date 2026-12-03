# Design — 002 Keep tasks in Postgres and answer 503 while the database is unreachable

## Decisions

- Tasks live in one Postgres table `tasks` reached through `DATABASE_URL` (provided by the system's `postgres` resource). The API keeps no task state in memory, so restarts, new versions and the 2 replicas all see the same list (AC-002.2, AC-002.3).
- Driver: psycopg 3 (`psycopg[binary]`, which bundles libpq, so the slim runtime image needs no apt package), used **async** from `async def` handlers, so client-side deadlines can cancel a hanging connect or query with `asyncio.timeout` (AC-002.4, AC-002.5).
- Departs from note "Use psycopg 3 with a small connection pool": the design opens one short-lived connection per request instead. Two reasons. First, psycopg_pool brings a lost connection back on a backoff that grows to tens of seconds, so `/ready` and the endpoints would recover late after an outage (AC-002.6). Second, psycopg sets its connect timeout to at least 2 s, which is over the 1 s budget. A connection to Postgres inside the cluster takes a few ms, and two replicas stay far below `max_connections`. A pool can come later, behind the same `Database` interface, if load ever needs it.
- Deadlines (from the spec's Timeouts): connect 1.0 s (`asyncio.timeout`), server-side `statement_timeout=1000` ms, and **one overall deadline of 1.8 s per request operation** (connect + statements + commit). So the `503` always arrives in under 2 s, even when the network drops packets without answering (AC-002.4, AC-002.5). `/ready` runs connect + `SELECT 1` under one 0.5 s deadline.
- Any `psycopg.OperationalError` (includes `QueryCanceled` from the statement timeout), `psycopg.InterfaceError`, `TimeoutError` or `OSError` while talking to the database becomes `DatabaseUnavailable`. One app-level exception handler turns it into `503 {"detail": ...}`. Other errors stay 500s, because they are bugs. Nothing is cached between requests, so the next request tries again and recovery needs no restart (AC-002.6).
- Schema at startup, idempotent and safe when two instances start at once. In one transaction: `pg_advisory_xact_lock(<constant>)`, then `CREATE TABLE IF NOT EXISTS` and `CREATE INDEX IF NOT EXISTS`. The advisory lock is needed because two concurrent `CREATE TABLE IF NOT EXISTS` can still fail on `pg_type`. The FastAPI lifespan runs it. If the database is down at startup, the app logs `schema_init_deferred` and still starts (`/ready` answers 503 meanwhile). The first later database operation runs the schema step before its own work, once per process (AC-002.1).
- `id` (`uuid4`) and `created_at` (`datetime.now(UTC)`, microseconds) are generated in Python and stored as given (`uuid`, `timestamptz` with microsecond precision). The `201` body is built from the same values, so a later `GET` returns them byte for byte. Rows read back are normalized with `.astimezone(UTC)` (the session also sets `TimeZone=UTC`), so the `Z` suffix holds (AC-002.2, AC-002.3).
- Order: `ORDER BY created_at, id`. Postgres compares `uuid` bytewise, which matches the order of the lowercase hex strings, as the contract wants.
- `422` bodies get a `rule` per entry from one `RequestValidationError` handler (AC-002.7). The title validator raises `PydanticCustomError` with the type `title-min` or `title-max`. The handler maps error types to contract rule ids (see Contract). It keeps `type` and `loc`, sets a fixed `msg` and drops `input` and `ctx`.
- If `DATABASE_URL` is unset, the conninfo is `""`, so libpq falls back to the `PG*` variables the system also provides. A `postgresql+<driver>://` prefix is normalized to `postgresql://`. The URL is never logged, because it contains the password.
- ADR (outlives this feature): Postgres is the system of record for tasks, using async psycopg 3, a connection per request with client-side deadlines, and schema-at-startup under an advisory lock (no migration tool). It is to be created with `cplat adr add task-storage-postgres` (see the plan's report).

## Modules

| Module | Responsibility | New / changed |
|---|---|---|
| `src/taskboard33_api/db.py` | `Database` (connections with deadlines, schema, ping), `DatabaseUnavailable`, `get_database()`, `reset_database()` | new |
| `src/taskboard33_api/tasks/models.py` | title validator raises `title-min` / `title-max` custom errors; due-date validator raises `due-date-format` | changed |
| `src/taskboard33_api/tasks/errors.py` | `validation_exception_handler`, which adds `rule` to every 422 entry | new |
| `src/taskboard33_api/tasks/store.py` | `TaskStore` on top of `Database` (INSERT, SELECT ordered), `get_task_store` dependency | changed (in-memory store removed) |
| `src/taskboard33_api/tasks/router.py` | `async def` handlers awaiting the store | changed |
| `src/taskboard33_api/main.py` | lifespan (schema), `/ready` database check, both exception handlers | changed |
| `pyproject.toml`, `uv.lock` | `psycopg[binary]>=3.2` (runtime), `testcontainers[postgres]>=4.8` (dev) | changed |
| `docs/env-vars.md` | `DATABASE_URL` and the `PG*` fallback | changed |

Interfaces (signatures, not code):

```python
# db.py
class DatabaseUnavailable(Exception): ...          # message is safe to log (no URL)

class Database:
    CONNECT_TIMEOUT = 1.0                          # s, asyncio.timeout around AsyncConnection.connect
    STATEMENT_TIMEOUT_MS = 1000                    # options="-c statement_timeout=1000 -c TimeZone=UTC"
    OPERATION_DEADLINE = 1.8                       # s, whole transaction() block
    READY_TIMEOUT = 0.5                            # s, ping()

    def __init__(self, conninfo: str) -> None: ...
    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[psycopg.AsyncConnection[Any]]: ...
        # new connection -> ensure schema once per instance -> BEGIN ... COMMIT -> close
        # all DB/timeout errors -> DatabaseUnavailable
    async def ensure_schema(self) -> None: ...     # raises DatabaseUnavailable; sets the instance's schema-ready flag
    async def ping(self) -> bool: ...              # SELECT 1 within READY_TIMEOUT; never raises

def get_database() -> Database: ...                # process-wide, built lazily from DATABASE_URL
def reset_database() -> None: ...                  # forget it (tests: other DATABASE_URL, simulated new process)

# tasks/store.py
class TaskStore:
    def __init__(self, db: Database) -> None: ...
    async def add(self, data: TaskCreate) -> Task: ...    # INSERT; returns the Task built from the inserted values
    async def list(self) -> list[Task]: ...               # SELECT ... ORDER BY created_at, id
def get_task_store(db: Annotated[Database, Depends(get_database)]) -> TaskStore: ...

# tasks/errors.py
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse: ...
```

### Test hook (for the testers' `tests/conftest.py`)

- Test database: `TEST_DATABASE_URL` when set, otherwise a session-scoped `testcontainers.postgres.PostgresContainer("postgres:16-alpine", driver=None)` (Docker is present locally and on `ubuntu-latest`).
- Autouse per test: `monkeypatch.setenv("DATABASE_URL", url)`, `reset_database()`, `await get_database().ensure_schema()`, `TRUNCATE tasks`. The existing `client`, `contract_send` (contract at-limit cases need a `201`) and `/ready` tests in `test_health.py` then work unchanged.
- Empty database (AC-002.1): `DROP TABLE IF EXISTS tasks`, `reset_database()`, then `with TestClient(app):`, which runs the lifespan.
- New process (AC-002.2) and second process (AC-002.3): `reset_database()` plus a new `with TestClient(app):`, or `uvicorn taskboard33_api.main:app` subprocesses on free ports with the same `DATABASE_URL` for full fidelity.
- Unreachable database (AC-002.4 to AC-002.6): point `DATABASE_URL` at a small in-test TCP proxy in front of the container, which the test can switch off (refuse or drop) and on again. For recovery, do **not** call `reset_database()`: the same process must recover by itself. `docker pause` on the container also works and exercises the deadlines.
- Spec 001's `task_store` fixture (an in-memory `TaskStore()` override) and the superseded AC-001.7 test in `tests/test_tasks_acceptance.py` no longer apply. Spec 001's other tests run unchanged on the truncated database.

## Contract

Binding as written in the spec's System context. Below are the API-side details the testers assert on.

### `GET /tasks`

- `200`: `[Task, ...]` ordered by `created_at`, then `id`; `[]` when empty.
- `503`: `{"detail": "The database is unavailable. Try again later."}` within 2 s (AC-002.4).

### `POST /tasks`

- Request and `201` body as in the spec (Task object: `id` UUID4 string, trimmed `title`, `due_date` `"YYYY-MM-DD"`|`null`, `created_at` ISO 8601 UTC ending in `Z`).
- `503`: same body as above within 2 s, nothing stored (AC-002.5).
- `422`: `{"detail": [{"type": str, "loc": [...], "msg": str, "rule": str}, ...]}`, one entry per failing check, nothing stored (AC-002.7):

| Cause | `loc` | `type` | `rule` | `msg` |
|---|---|---|---|---|
| `title` missing, `null` or not a string | `["body", "title"]` | `missing` / `string_type` | `title-required` | `Enter a title of 1 to 200 characters` |
| `title` empty or only whitespace | `["body", "title"]` | `title-min` | `title-min` | `Enter a title of 1 to 200 characters` |
| `title` longer than 200 after trimming | `["body", "title"]` | `title-max` | `title-max` | `Enter a title of 1 to 200 characters` |
| `due_date` not a `YYYY-MM-DD` calendar date | `["body", "due_date"]` | `due-date-format` | `due-date-format` | `Enter a date as YYYY-MM-DD` |
| body missing, not JSON or not an object | `["body"]` (FastAPI's) | FastAPI's | `title-required` | FastAPI's |

### Probes

- `/health`: `200 {"status": "ok"}` always, also when the database is down (AC-002.6).
- `/ready`: `200 {"status": "ready"}` when `SELECT 1` succeeds within 0.5 s, else `503 {"status": "unavailable"}`. It is checked on every call (AC-002.1, AC-002.6).

### Smoke

- Unchanged: `test_smoke_ac_001_1.py` (POST, `writes`, dev only) and `test_smoke_ac_001_3.py` (`GET /tasks` 200, read-only in every environment). They now exercise Postgres.

## Data

```sql
CREATE TABLE IF NOT EXISTS tasks (
    id          uuid        PRIMARY KEY,
    title       text        NOT NULL CHECK (char_length(title) BETWEEN 1 AND 200),
    due_date    date        NULL,
    created_at  timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS tasks_created_at_id_idx ON tasks (created_at, id);
```

Run by `Database.ensure_schema()` after `SELECT pg_advisory_xact_lock(<fixed bigint>)` in the same transaction. There is no migration tool and no data to migrate, because the earlier store was in memory.
