# Windows reliability policy

- Treat paths, process handles, consoles, file locks, and shutdown as Windows-specific failure surfaces.
- Every child process needs an owner, bounded startup/readiness behavior, cancellation, exit observation, and cleanup on all error paths. Follow `NO_ORPHAN_PROCESSES.md`.
- Use argument arrays or Tauri APIs; never concatenate untrusted strings into shell commands.
- Use a process-tree strategy appropriate to Windows (Job Objects or a documented equivalent) for interactive terminal descendants.
- Test paths with spaces, Unicode, long-running children, broken pipes, application exit, and forced child exit.
- Do not claim installer or native-process reliability from formatting/type checks alone; require a Windows execution result.
