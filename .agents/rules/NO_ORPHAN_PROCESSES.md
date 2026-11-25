# Rule: NO_ORPHAN_PROCESSES

**Priority:** HIGH

## Rule

Every spawned subprocess must be tracked and cleaned up.

You MUST:
- Track the Python bridge PID after spawn
- Write a lock file with the PID
- Clean up the lock file on shutdown
- Terminate the Python process gracefully (SIGTERM → wait 5s → SIGKILL) on app exit
- Detect stale lock files and clean them up on startup
- Ensure single-instance enforcement via the lock file

You MUST NOT:
- Spawn the Python process and forget the handle
- Leave `bridge.lock` on disk after the process exits
- Allow two simultaneous Python bridge processes

## Windows Notes

- Use `OpenProcess(SYNCHRONIZE, FALSE, pid)` to check if a PID is alive
- Use `TerminateProcess` only as a last resort
- The bridge server already implements `_is_pid_alive` for Windows
