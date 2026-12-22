# System architecture

Status: describes current boundaries and intended direction; implementation state is tracked in [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).

## Four boundaries
- **Desktop experience:** React/TypeScript panels and typed UI state in `apps/desktop/src/`.
- **Native desktop system:** Tauri 2/Rust commands, filesystem/workspace helpers, terminal module and sidecar manager in `apps/desktop/src-tauri/`.
- **Python intelligence:** existing sessions, tools, approval manager, memory, browser and CLI. `kryth/bridge/` adapts these through HTTP/WebSocket.
- **Local development services:** package managers, Python/Rust toolchains, local data and installer/build pipeline; these are not runtime authority.

## Data flow
The current Rust command layer can start the Python bridge and read its discovery file. The React bridge client connects to the loopback WebSocket and sends bridge commands. Python routes requests to existing services and streams bridge events. This scaffold is not yet an end-to-end verified desktop workflow.

## Authority
Python is the agent and approval authority. Rust owns native process and terminal boundaries. React requests typed actions and renders validated DTOs. The interactive terminal is distinct from the Python agent's shell tools.

## Persistence
Python already has SQLite-backed `SessionStore`. The desktop currently has workspace state scaffolding, but no verified desktop SQLite schema/migration layer. Do not introduce a second source of session truth before an ADR.

## Recovery
Bridge discovery includes process identity and service epoch. The Python bridge emits `state_snapshot`; frontend reconnect/replay semantics and exact event acknowledgements remain acceptance work. See [EVENT_PROTOCOL.md](EVENT_PROTOCOL.md) and [RUNTIME_INTEGRATION.md](RUNTIME_INTEGRATION.md).

## File writes
The editor sends its last-read content with a save. Rust rejects the write if current disk text differs and the UI retains the dirty buffer with an error. This narrows accidental overwrites but is not an atomic compare-and-swap; concurrent writes remain a release test/gap.

## Platform support
The checked-in native implementation is Windows-first (ConPTY/process behavior). macOS/Linux support is an architectural goal only until platform-specific process/terminal/package tests pass.
