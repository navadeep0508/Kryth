# Database and persistence schema

## Current state
The Python runtime contains `agent/store.py` with SQLite-backed session persistence. The desktop code currently has a workspace store scaffold. No desktop-owned schema or migration system has been verified, and no table set is claimed as implemented here.

## Ownership decision
Avoid duplicating Python's session database. A future desktop database may persist workspaces, UI state, recent files and settings only after an ADR defines ownership, migration, export and recovery behavior. Credentials belong in OS secure storage, not SQLite or frontend state.

## Candidate desktop entities (proposed, not implemented)
`workspaces`, `workspace_state`, `recent_files`, nonsecret `settings`, and references to Python-owned sessions/tasks/events/approvals. Do not mirror session transcript data without a concrete query/recovery requirement.

## Migration requirements
Use versioned transactional migrations; test fresh install, upgrade from each supported schema, interruption/rollback, backup and uninstall data preservation. Use parameterized queries and constrain DB location to the user data directory.
