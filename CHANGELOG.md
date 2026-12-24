# Changelog

All notable changes to KRYTH Desktop are documented in this file.

## [0.1.0] - 2026-12-24

### Added
- Native Windows x64 Tauri 2 + React 19 desktop shell with NSIS installer (`KRYTH_0.1.0_x64-setup.exe`).
- Three-layer agent output UI: compact single-line activity timeline, expandable tool/diff details, plan checklist, and run summary footer.
- Integrated Edge/WebView2 internal browser panel with multi-tab isolation and isolated virtual-pointer actions.
- Embedded ConPTY terminal (`@xterm/xterm`).
- End-to-end monotonic startup tracing (`startupTrace.ts`, Rust `record_startup_milestone`).
- 20-case Windows workspace-boundary security regression suite and WebSocket cancellation regression suite.

### Changed / Performance
- **Python lazy imports:** Deferred `KrythService`, `Agent`, `python-docx`, and `tiktoken` imports (`bridge_bound_ms` median reduced from `3,161 ms` in Phase 0 to `82.6 ms` in Phase 2 across 15 release launches).
- **Persistent ACL hardening:** Added `.acl_hardened` marker in `kryth/bridge/server.py` so `icacls.exe` runs once per `data_root` rather than every boot.
- **Staged frontend hydration & code splitting:** Lazy-loaded `KrythManagementViews`, `KrythModals`, and `KrythRightPanel` (Vite entry chunk reduced from `1,091.07 kB` to `964.43 kB`), parallelized lifecycle checks, and removed the `450 ms` splash floor for returning users (`composer_interactive` median `5,115 ms`, first visible frame `555 ms` median).

### Fixed
- **P0 Workspace Boundary Bypass:** Removed unconditional `outside_paths` pre-approval in `tools/registry.py` and `outside_workspace_auto_approved` bypass in `safety/approval.py`.
- **P1 WebSocket Command Starvation:** Dispatched `submit_prompt`/`send_message` as background `asyncio.Task`s in `kryth/bridge/server.py` so `agent_cancel` (`9.9 ms` median ack) and `get_state` remain non-blocking.
- **P1 Frozen Sidecar `test_runner` Bug:** Added `_resolve_python_executable()` in `tools/core/test_runner.py` so PyInstaller-frozen builds resolve workspace `.venv` or system Python instead of spawning `kryth-bridge.exe`.
