# Architecture decision records

| ADR | Decision |
|---|---|
| [001](001-task-storage-postgres.md) | Tasks are stored in Postgres via async psycopg 3, one connection per request with client-side deadlines, schema created at startup under an advisory lock |
