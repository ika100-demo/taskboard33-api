---
spec_id: 001-create-and-list-tasks-in-memory
title: Create and list tasks (in memory)
status: done
priority: P1
shape: service-python
---

# 001 — Create and list tasks (in memory)

## Problem

The Task API has no tasks yet: it answers only health, readiness and ping. Clients of the taskboard (such as its web front end) cannot record a task or show the tasks they have. This first feature gives them the smallest useful core, creating a task with a title and an optional due date and listing all tasks, kept in the service's memory so that it needs no database yet.

## Stories

As a taskboard user (through a client of the API), I want to create a task with a title and, if I like, a due date, so that I do not forget what I have to do.

As a taskboard user, I want to see all tasks I created, so that I know what is still ahead of me.

## Acceptance criteria

- **AC-001.1** Given the service is running, when a client sends `POST /tasks` with the JSON body `{"title": "Buy milk", "due_date": "2026-12-24"}`, then the response is `201` with a JSON object holding `id` (a non-empty string unique among all tasks), `title` `"Buy milk"`, `due_date` `"2026-12-24"` and `created_at` (an ISO 8601 UTC timestamp). (smoke)
- **AC-001.2** Given the service is running, when a client sends `POST /tasks` with `{"title": "Call Anna"}` (no `due_date`, or `"due_date": null`), then the response is `201` and the returned task has `due_date` `null`.
- **AC-001.3** Given tasks "A", "B" and "C" were created in this order, when a client sends `GET /tasks`, then the response is `200` with a JSON array holding exactly those three tasks, each with the same `id`, `title`, `due_date` and `created_at` as returned on creation, in creation order (oldest first); with no tasks created, the array is empty `[]`. (smoke)
- **AC-001.4** Given the service is running, when a client sends `POST /tasks` whose `title` is missing, not a string, empty, only whitespace, or longer than 200 characters after trimming leading and trailing whitespace, then the response is `422` with a JSON body naming the `title` field, and a following `GET /tasks` does not contain a new task.
- **AC-001.5** Given the service is running, when a client sends `POST /tasks` whose `due_date` is not a calendar date in the form `YYYY-MM-DD` (for example `"24.12.2026"`, `"2026-02-30"` or `"2026-12-24T10:00:00"`), then the response is `422` with a JSON body naming the `due_date` field, and no task is created.
- **AC-001.6** Given a title with leading or trailing whitespace such as `"  Buy milk  "`, when the task is created, then the returned and listed `title` is `"Buy milk"`.
- ~~**AC-001.7**~~ superseded by AC-002.2 on 2026-12-03: Given tasks were created, when the service process is restarted, then `GET /tasks` returns `[]`, because tasks live only in the memory of the running process.

## Non-goals

- A database or any storage that survives a restart.
- Reading, editing, completing or deleting a single task.
- Filtering, sorting options, search and pagination of the list.
- Users, authentication and per-user task lists: `POST /tasks` and `GET /tasks` are open without credentials in every environment, like `/health` and `/ping`; authentication may come in a later spec.
- Due times or time zones; a due date is a calendar date only.
- Tasks shared between several running instances of the service.

## Assumptions

- **A1** The endpoints are `POST /tasks` and `GET /tasks`, with JSON field names `id`, `title`, `due_date`, `created_at` (other option: other paths or camelCase names such as `dueDate`; affects AC-001.1, AC-001.2, AC-001.3).
- **A2** A due date is a calendar date `YYYY-MM-DD` without time or time zone (other option: a full ISO 8601 date-time; affects AC-001.1, AC-001.5).
- **A3** A due date in the past is accepted, since users may record overdue tasks (other option: reject past dates with `422`; affects AC-001.5).
- **A4** A title is trimmed and must hold 1 to 200 characters after trimming (other option: no trimming, other length limit; affects AC-001.4, AC-001.6).
- **A5** Invalid input is answered with `422` and a JSON body naming the offending field, the framework's usual validation error (other option: `400` with a custom error format; affects AC-001.4, AC-001.5).
- **A6** The task `id` is a server-generated opaque string (such as a UUID), never chosen by the client (other option: sequential integers; affects AC-001.1).
- **A7** The list is returned whole, oldest first, without pagination or a cap on the number of tasks (other option: newest first, or a page limit; affects AC-001.3).
- **A8** Duplicate titles are allowed; each `POST` creates a new task (other option: reject duplicates with `409`; affects AC-001.1).

## Notes for the architect

- Tasks are kept per process: with more than one replica, or several worker processes, clients would see different lists. Run one replica and one worker while this spec holds, or make that limit visible in the system repo's component entry.
- The smoke check of AC-001.1 creates data and therefore runs only in dev (title `smoke-<uuid>`); AC-001.3's smoke check should be a read-only `GET /tasks` answering `200` with an array, so that staging and prod have a read-only check.

## Open questions

- ~~May anyone who reaches the service create and list tasks without authentication, like the existing health and ping endpoints? (suggested: yes, open in every environment for now; users and authentication come in a later spec, and tasks are lost on restart anyway; affects AC-001.1, AC-001.3)~~ Answered 2026-12-03: yes, open in every environment for now; folded into the non-goals (AC-001.1 and AC-001.3 need no credentials).

<!-- Priority levels (spec 196) for the product-manager's PRIORITY line: P0 an outage, data loss, a security problem, or something that blocks all other work; P1 a normal bug or feature; the fallback when nothing signals urgency; P2 cosmetic, a convenience, or something with an easy workaround. A reason is "P<n>: <phrase>", one of: P0: outage, data loss, security problem, blocks all other work; P1: normal bug or feature; P2: cosmetic, convenience, easy workaround. -->

## Changelog

- 2026-12-03 created
- 2026-12-03 priority P1 proposed: P1: normal bug or feature
- 2026-12-03 amended: open question on access answered (open without authentication in every environment), folded into the non-goals
- 2026-12-03 approved
- 2026-12-03 building
- 2026-12-03 done
- 2026-12-03 AC-001.7 superseded by AC-002.2
