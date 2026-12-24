# KRYTH Desktop — Release Candidate Validation Report

**Date:** 2026-12-23  
**Release Candidate Artifacts:**
- `apps/desktop/src-tauri/target/release/kryth-desktop.exe` (`18,496,512` bytes)
- `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe` (`55.02 MiB`)

---

## 1. Verification Matrix

| Area | Command / Method | Status | Exact Outcome |
|---|---|---|---|
| **Rust Check** | `cargo check --target-dir target/rc_check` (in `apps/desktop/src-tauri/`) | **PASS** | `Finished dev profile [unoptimized + debuginfo] target(s) in 2m 02s` (0 errors) |
| **Rust Unit & Integration Tests** | `cargo test --lib --target-dir target/rc_check` (in `apps/desktop/src-tauri/`) | **PASS** | `103 passed; 0 failed; 0 ignored` (`7.49s`), including `live_python_sidecar_auth_streaming_disconnect_and_reconnect` and `history_tests::*` |
| **Python Bridge Metadata** | `.venv\Scripts\python.exe -m kryth.bridge --describe` | **PASS** | Exit code `0`, `protocolVersion: 1`, `bridgeProtocolVersion: "1.0"`, `serviceName: "kryth-bridge"` |
| **Python Test Suite** | `.venv\Scripts\python.exe -m pytest --ignore=.agents -q --tb=short` | **PASS (0 repo tests)** | `pyproject.toml` sets `testpaths = ["tests"]`; no `tests/` dir exists at repo root (`0` app tests). Unrelated `.agents/skills/brag/scripts/tests/test_analyze_music_cues.py` requires `librosa` (not a KRYTH dependency) |
| **Frontend TypeScript** | `npm run type-check` (`tsc -p tsconfig.json --noEmit` in `apps/desktop/`) | **PASS** | Exit code `0` |
| **Frontend Unit Tests** | `npm test` (`vitest run` in `apps/desktop/`) | **PASS** | `4/4` tests passed (`src/services/agentActivity.test.ts`) |
| **Frontend Production Build** | `npm run build` (in `apps/desktop/`) | **PASS** | Exit code `0` (`vite build` in `14.90s`) |
| **Tauri Release + NSIS Installer Build** | `npm run tauri:build` (in `apps/desktop/`) | **PASS** | Built `kryth-desktop.exe` (`4m 30s`) and `KRYTH_0.1.0_x64-setup.exe` (`55.02 MiB`) |
| **Installer: Install / Uninstall / Reinstall** | `KRYTH_0.1.0_x64-setup.exe /S /D=%TEMP%\kryth-rc-install` -> `uninstall.exe /S` -> reinstall | **PASS** | Install exit `0`; uninstall exit `0` (`exe_still_exists: False`); reinstall exit `0` (`exe_exists: True`) |
| **Installed App CUA-Driver Regression** | `cua-driver 0.85.0` attached to installed `kryth-desktop.exe` (`http://tauri.localhost/`) | **PASS** | Verified launch (`~382ms` setup), sidecar `Connected`, simple agent task (`9 * 12 = 108`, no initial `✓ Completed` flash, no duplicate badge), WebView2 launch + `New tab` title (`"New tab"`, no raw hex ID), clean window close |

---

## 2. Hardening Changes Applied in This Pass

1. **WebView2 Reliability ([KrythManagedBrowser.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythManagedBrowser.tsx#L497-L515)):** Reset `loading` state immediately when closing the active tab before `syncTabs()` refreshes from Rust.
2. **Accessibility Hardening ([KrythExecutionView.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythExecutionView.tsx#L173), [KrythPlanChecklist.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythPlanChecklist.tsx#L43), [KrythFileChangesSummary.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythFileChangesSummary.tsx#L73)):** Added explicit `focus-visible` brand rings to `ToolGroupRow`, `ActivityRow`, `KrythPlanChecklist`, and `KrythFileChangesSummary` toggle buttons.

---

## 3. Known Limitations & Environmental Notes

- `ruff` and `mypy` are not installed in `.venv` (`No module named ruff` / `No module named mypy`), so Python lint/static type checks from `[project.optional-dependencies].lint` were not executed.
- Root `pytest` without `--ignore=.agents` attempts to collect `.agents/skills/brag/scripts/tests/test_analyze_music_cues.py`, which depends on `librosa` (an external skill script dependency, not part of KRYTH).
- Unattended `cargo check` against the default `target/debug` directory fails with `os error 32` if an external `kryth-desktop.exe` dev instance is running; using `--target-dir target/rc_check` or closing `kryth-desktop.exe` resolves this.
