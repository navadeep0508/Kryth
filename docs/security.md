# Security Model

- **Deny-by-default Tauri capabilities:** Only explicitly allowlisted permissions exist in `apps/desktop/src-tauri/capabilities/default.json` (including `core:window:allow-set-theme`).
- **Credential protection:** API keys live in backend keyring/config storage — never in frontend state or logs.
- **Workspace containment:** Filesystem tools and `agent_self_test` validate targets remain inside the active workspace root (`utils.paths.is_within`).
- **Command & approval safety:** Dangerous shell patterns and out-of-workspace targets are checked before execution.
- **Untrusted content:** Web pages, terminal output, and repository text are treated as untrusted data.
