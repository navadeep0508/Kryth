---
name: tauri2-desktop
description: Tauri 2 commands, events, capabilities, IPC security and Windows packaging for KRYTH.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: rust; cargo; tauri command; src-tauri; clippy; borrow; sidecar supervision; release
  stack: tauri
  phase: implement
---

# Tauri 2 Desktop Integration

## Architecture boundary

React → Tauri IPC (`invoke`/events) → Rust commands → Python bridge (WebSocket
sidecar). Each hop has one owner:

- **Rust** owns windows, filesystem, process supervision of the sidecar, and
  native OS calls.
- **Python** owns agent reasoning, tool execution, and approval decisions.
- **React** owns rendering and typed requests only.

Adding a second path around any of these (e.g. shell execution from the renderer)
is a security regression, not a shortcut.

## Commands and events

- `#[tauri::command]` functions: validate arguments, return `Result<T, String>`
  with a user-safe message, and keep them free of business logic.
- Register every command in the builder; a command that is not registered is a
  runtime "not allowed" error.
- Events: stable names (`user_input_required`, `agent_event`), stable payload keys,
  and typed mirrors in `src/types/bridge.ts`. Version a payload when it must change.
- Never emit secrets in events (rule `[CREDENTIALS_NEVER_LOGGED]`).

## Capabilities and security

- `[TAURI_DENY_BY_DEFAULT]`: every capability in `src-tauri/capabilities/*.json`
  must be explicitly allowlisted; grant the narrowest scope that works.
- No `shell:allow-execute` for arbitrary commands. The sidecar is started by Rust
  supervision code, not by a renderer-initiated generic shell call.
- Keep `withGlobalTauri` off; use the typed `@tauri-apps/api` imports.
- CSP in `tauri.conf.json` stays restrictive; new remote origins need a reason.

## Process supervision

- Spawn the Python sidecar once, health-poll it, and own its lifecycle.
- Always reap children on window close, app exit, and crash paths — no orphans
  (`[NO_ORPHAN_PROCESSES]`). Test the shutdown path, not just startup.
- Log to a bounded file, redact tokens, and never block the runtime while waiting.

## Windows packaging

- Release builds use the configured bundle targets (NSIS/MSI) and the code-signing
  path documented in `docs/M10_2_WINDOWS_CODE_SIGNING.md`.
- The sidecar binary is bundled as a resource; confirm it resolves at runtime
  from the installed location, not from the developer's source tree.
- Test on a clean machine profile: no Python on PATH, no dev environment.

## Verification

```
cd apps/desktop
rtk npm run type-check
rtk cargo clippy --all-targets -- -D warnings
rtk cargo test
rtk npm run tauri:dev
```

A dashboard that builds is not a dashboard that works: state what you actually
ran and what you could not exercise.
