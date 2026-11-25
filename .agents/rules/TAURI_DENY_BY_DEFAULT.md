# Rule: TAURI_DENY_BY_DEFAULT

**Priority:** HIGH — Security constraint

## Rule

Tauri 2 uses a capability-based permission system. ALL capabilities are DENIED by default.

You MUST:
- Define explicit capabilities in `src-tauri/capabilities/`
- Grant ONLY the minimum permissions needed
- Use scoped filesystem access — restrict to workspace directory and app data dir
- Never grant `shell:execute-any` — only specific allowlisted executables
- Never grant HTTP client access to arbitrary URLs from the renderer

## Required Capabilities

| Capability | Scope |
|---|---|
| `fs:read` | Workspace directory + config dir only |
| `fs:write` | Workspace directory only |
| `shell:execute` | Python sidecar only (via `tauri-plugin-shell`) |
| `window:create` | Main window only |

## Forbidden

- `shell:execute-any`
- `fs:read-all`
- `fs:write-all`
- `http:fetch` from renderer (use Rust commands instead)
