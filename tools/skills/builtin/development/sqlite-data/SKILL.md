---
name: sqlite-data
description: Schema design, migrations, transactions and query safety for KRYTH's SQLite persistence.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: sqlite; schema; migration; database; index; query plan; transaction
  stack: sqlite
  phase: implement
---

# SQLite Data Engineering

## Schema design

- Normalize what must stay consistent; denormalize only with a documented
  read-path reason.
- Every table has an explicit primary key; prefer stable text IDs over implicit
  rowids for anything the bridge or UI references.
- `NOT NULL` by default; nullable only when "unknown" is a real state. Add
  `CHECK` constraints for enum-like columns.
- Timestamps: store UTC ISO-8601 text or integer epoch consistently, and say which
  in the schema comment.
- Index what the queries filter/sort on — then verify with `EXPLAIN QUERY PLAN`
  instead of guessing.

## Migrations

1. Migrations are forward-only, numbered, and idempotent per step.
2. Never edit a migration that has shipped; add a new one.
3. Each migration runs in a transaction; backfill in batches so a large table does
   not lock the app.
4. Add columns with defaults rather than rewriting tables when SQLite allows it.
5. Test upgrade **and** downgrade/failure: apply to a copy of an old fixture DB,
   assert row counts and constraints, and prove the app still opens it.

## Transactions and concurrency

- Wrap multi-statement invariants in one transaction (`BEGIN IMMEDIATE` for
  write-intent) so a crash cannot leave half a turn persisted.
- Enable WAL for the desktop database; keep one writer at a time.
- Handle `SQLITE_BUSY` with a bounded retry and jitter, never an infinite loop.
- Parameterize every value. String-built SQL is both an injection risk and a
  correctness bug.

## Query quality

- Select explicit columns; `SELECT *` breaks on schema evolution.
- Paginate anything that can grow; a UI list must never load an unbounded table.
- Use `EXPLAIN QUERY PLAN` before and after an index change; report the plan, not
  the guess.
- Keep queries out of render loops; cache and invalidate deliberately.

## Integrity and security

- Foreign keys ON (`PRAGMA foreign_keys = ON`) per connection.
- Store credentials in the OS keyring, never in the database.
- Backups: `VACUUM INTO` a copy before destructive migrations; test restore.
- Audit state transitions that matter (approvals) append-only.

## Verification

```
rtk py -3 -m pytest tests -k "database or migration" -q
```

Report the migration applied, the plan/rows checked, and any consumer that must
change with the schema.
