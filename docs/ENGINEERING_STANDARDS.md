# KRYTH Engineering Standards

1. **Python Engine is Source of Truth:** All AI reasoning, tool execution, context management, and approval enforcement remain in Python (`agent/`, `tools/`, `safety/`).
2. **Backend-Only Security Enforcement:** Approval policies (`ApprovalManager`) and workspace path confinement (`workspace/mod.rs`) are enforced in Python and Rust, never solely in React.
3. **Zero Credential Exposure:** `service_token` is never logged, persisted to `localStorage`, or emitted in Tauri renderer events.
4. **Deny-by-Default Capabilities:** `src-tauri/capabilities/default.json` explicitly allowlists only required permissions.
5. **No Regressions:** All Python (`pytest`), TUI (`bun test`), Desktop (`vitest`), and Rust (`cargo test`) suites must pass at every milestone gate.
6. **Clean Process Lifecycle:** Spawned Python bridge and terminal shell processes are tracked and terminated on app exit.
