# KRYTH Phase 3 — Regression Report

## 1. Defects Fixed & Re-Verified

1. **Non-blocking WebSocket command dispatch ([kryth/bridge/server.py](file:///c:/Users/navadeep/Documents/projects/kryth/kryth/bridge/server.py)):**
   - Dispatched `submit_prompt`/`send_message` as background `asyncio.Task`s so `agent_cancel`, `approval_response`, and `get_state` are never starved.
   - Re-verified via `WF7` (`cancelled_end=True` + follow-up `8 * 9 = 72`).
2. **Workspace-boundary path-traversal bypass ([tools/registry.py](file:///c:/Users/navadeep/Documents/projects/kryth/tools/registry.py), [safety/approval.py](file:///c:/Users/navadeep/Documents/projects/kryth/safety/approval.py)):**
   - Stopped pre-approving `outside_paths` and removed `outside_workspace_auto_approved` bypass; unapproved out-of-workspace writes now fail closed.
   - Re-verified via `I04` (`PASS` in `5,480.5 ms`).
3. **PyInstaller frozen `sys.executable` in `test_runner` ([tools/core/test_runner.py](file:///c:/Users/navadeep/Documents/projects/kryth/tools/core/test_runner.py)):**
   - Added `_resolve_python_executable()` so `pytest` / `unittest` never spawns the frozen sidecar exe.
   - Re-verified via `C04` (`PASS` in `66,192.8 ms`) and standalone `B04` (`PASS` in `20,584.9 ms`).

## 2. Final Build & Test Gates

| Gate | Command | Result |
|---|---|---|
| Frontend Type-Check | `npm run type-check` (`apps/desktop`) | **PASS** (0 errors) |
| Frontend Unit Tests | `npm test` (`apps/desktop`) | **PASS** (4/4 `vitest`) |
| Rust Unit & Integration Tests | `cargo test --lib --target-dir target/rc_check` (`apps/desktop/src-tauri`) | **PASS** (103/103) |
| Packaged Sidecar Build | `scripts/build_desktop_bridge.ps1` | **PASS** (`82.26 MB`, `--describe` OK) |
| Release Desktop + NSIS Build | `npm run tauri:build` (`apps/desktop`) | **PASS** (`kryth-desktop.exe` + `KRYTH_0.1.0_x64-setup.exe` `91.81 MiB`) |
| Desktop CUA E2E | `cua-driver 0.85.0` on final release `kryth-desktop.exe` | **PASS** (`WF5`, `G06`, `F06`, `M`) |
