# Project architecture policy

## Required boundaries
- Desktop React/TypeScript owns presentation and typed UI state.
- Tauri Rust owns native IPC, local filesystem/PTY operations, and child-process supervision.
- The existing Python package owns agent reasoning, tool registry, approvals, memory, browser engine, and CLI.
- The authenticated localhost bridge is the desktop adapter; do not expose Python classes as frontend contracts.

## Change rules
- Preserve the `kryth` CLI and PyPI entry points. Add an adapter instead of porting runtime logic.
- Keep the interactive ConPTY terminal separate from agent tools that execute through Python.
- Update architecture docs and protocol tests when a public boundary changes.
- Record proposed boundary changes as an ADR under `docs/decisions/` before implementation.

## Validation
Inspect `pyproject.toml`, bridge protocol/service, `apps/desktop/src-tauri/`, and `apps/desktop/src/` before changing a boundary. Run the owning layer's tests and the Python regression suite.
