---
name: database-sql
description: Explicit keys/indexes, N+1 prevention, SQLite WAL safety.
---

# Databases & SQL Architecture

Build reliable schemas, prevent N+1 query regressions, and keep migrations backward-compatible.

- Enforce explicit primary/foreign keys, `NOT NULL` constraints, and targeted indexes for frequent `WHERE`/`JOIN`/`ORDER BY` columns.
- Eliminate N+1 queries via joins or batching; inspect slow queries with `EXPLAIN`.
- For SQLite, enable WAL mode and keep write transactions short. Keep schema migrations backward-compatible and rollback-safe.
