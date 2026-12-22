# Memory & Shadow-Git Checkpoints

## Persistent Key-Value Memory (`memory`)
- Supports case-insensitive actions: `set`, `get`, `delete`, `list`, `clear`.
- Writes atomically via UTF-8 temp file + `os.replace()`.
- Verifies postconditions with read-after-write (`set`) and read-after-delete (`delete`, idempotent when absent).

## Shadow-Git Checkpoints
- Tracks workspace snapshots independently from your main Git branch so you can inspect diffs and rewind safely from the **Memory & Checkpoints** view.
