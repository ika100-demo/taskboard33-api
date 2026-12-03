# Verification — 001 Create and list tasks (in memory)

**Result:** pass
**Commit:** 8db29b6 · **Base:** e31b063 · **Trace:** 7/7 criteria named by tests

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-001.1 | met | `tests/test_tasks_acceptance.py::test_create_task_returns_201_with_contract_shape`, `::test_task_ids_are_unique`, smoke `tests/test_smoke_ac_001_1.py::test_smoke_create_task` | `src/taskboard33_api/tasks/router.py:17`, `src/taskboard33_api/tasks/store.py:17-26` (uuid4 id, `datetime.now(UTC)`) | asserts 201, exact field set, non-empty string id, title, due_date, `created_at` ending in `Z` and parsing as UTC; uniqueness over 5 creations |
| AC-001.2 | met | `tests/test_tasks_acceptance.py::test_due_date_absent_or_null` (absent and `null`) | `src/taskboard33_api/tasks/models.py:17`, `:30-31` | asserts 201 and `due_date` present and `null` |
| AC-001.3 | met | `tests/test_tasks_acceptance.py::test_list_in_creation_order`, `::test_list_is_empty_without_tasks`, smoke `tests/test_smoke_ac_001_3.py::test_smoke_list_tasks` | `src/taskboard33_api/tasks/router.py:25-28`, `src/taskboard33_api/tasks/store.py:28-30` | full equality of listed vs. created objects (all four fields), order A, B, C, isolated store per test; empty list `[]` |
| AC-001.4 | met | `tests/test_tasks_acceptance.py::test_invalid_title_gives_422` (missing, null, int, bool, list, empty, whitespace, 201 chars, 201 chars padded), `::test_title_of_200_chars_after_trim_ok` | `src/taskboard33_api/tasks/models.py:16`, `:19-25` | asserts 422, `["body","title"]` in `loc`, and following `GET /tasks` is `[]`; 200-char boundary accepted |
| AC-001.5 | met | `tests/test_tasks_acceptance.py::test_invalid_due_date_gives_422` (all three spec examples plus more), `::test_past_due_date_is_accepted` | `src/taskboard33_api/tasks/models.py:27-37` | asserts 422, `["body","due_date"]` in `loc`, no task created; past date accepted (A3) |
| AC-001.6 | met | `tests/test_tasks_acceptance.py::test_title_is_trimmed` | `src/taskboard33_api/tasks/models.py:22-25` | asserts returned and listed title `"Buy milk"` |
| AC-001.7 | met | `tests/test_tasks_acceptance.py::test_restart_starts_with_empty_list` | `src/taskboard33_api/tasks/store.py:33-37` (module-level store, nothing read from disk or env) | restart simulated by reloading the store module against the real (non-overridden) store; the router's `get_task_store` reads the module global, so the reload is observed; asserts 200 and `[]` |

## Non-goals

No database or persistence, no single-task read/edit/complete/delete routes, no filtering, sorting options, search or pagination, no authentication dependency, no due times or time zones, no cross-instance sharing. `main.py` only adds `app.include_router(tasks.router)` (`src/taskboard33_api/main.py:26`); `/health`, `/ready`, `/ping`, `/metrics` unchanged. ✔

## Deviations from the plan

- `tests/conftest.py`, `tests/test_tasks_acceptance.py`, `tests/test_smoke_ac_001_1.py`, `tests/test_smoke_ac_001_3.py` are in no task's `files`: acceptable, they are the acceptance and smoke tests written from the criteria before the build, and the `task_store` fixture is the design.md test hook.
- `docs/specs/001-.../{design,plan,spec}.md` changed outside task files: acceptable, spec workflow artifacts (status `building`).
- Both tasks t1 and t2 are `done: true`. No other deviations.

## Contract

Matches `design.md`: `TaskCreate` (StrictStr title, trimmed 1..200; before-validator for `due_date`), `Task` with `id`, `title`, `due_date`, `created_at`; 201/200/422 with FastAPI's default body; no auth. No `contract/` copy exists, so `tests/test_contract.py` has no cases. ✔

## Suppressions in acceptance tests

| File | Line | Rule | False positive |
|---|---|---|---|
| `tests/test_tasks_acceptance.py` | 133 | `noqa: I001` | no (the local import block is genuinely unsorted), but harmless: style only, it changes nothing the test asserts |

## Mutation check (report only)

13 of 13 mutants of the changed code were caught by the acceptance tests (100 %; spec 152, report only).
