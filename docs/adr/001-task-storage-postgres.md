# ADR-001: Task storage postgres

**Status:** Proposed (2026-12-03)

## Context

Spec 002 moves tasks from memory to Postgres and requires the API to answer 503 while the database is unreachable, and to recover quickly afterwards (AC-002.6). The spec suggested a small connection pool, but a pool brings lost connections back slowly after an outage, and psycopg's connect timeout is at least 2 s, over the 1 s budget. Details: `docs/specs/002-keep-tasks-in-postgres-and-answer-503/design.md`.

## Decision

Tasks are stored in Postgres via async psycopg 3, one connection per request with client-side deadlines, schema created at startup under an advisory lock

## Consequences

- Recovery after an outage is immediate: the next request opens a fresh connection.
- Each request pays a connection setup cost; revisit with a pool if latency matters and recovery can be kept fast.
- Concurrent replicas can start safely, since schema creation is serialised by the advisory lock.
- A later change must keep the 1 s client-side deadline and the 503 mapping.
