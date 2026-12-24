# KRYTH Phase 6 — Final Release Hardening & Production Certification

**Date:** 2026-12-24  
**Version:** `0.1.0` (Phase 6 RC)  
**Branch / Base Commit:** `main` @ `66cb2a8fe09b895ff6e7b99d083445cd45e80988` (plus Phase 6 working-tree hardening changes)  
**Final Certification Status:** **CERTIFIED READY FOR RELEASE** (with explicit `bsk` external extension scope note below)

---

## 1. Historical Baseline Protection (Phase 0)

- Audited baseline in [kryth-phase6-baseline-audit.md](file:///c:/Users/navadeep/Documents/projects/kryth/docs/kryth-phase6-baseline-audit.md).
- Preserved historical Phase 4 certified binaries in `artifacts/phase-4/release-backup/` before building Phase 6 RC:
  - `kryth-desktop.exe`: `749eeaf73e7169358f308d8938234434e060e33b3053fdcfec058ccc55358986`
  - `KRYTH_0.1.0_x64-setup.exe`: `b2b42e7f2d092ef531f3627b6d08e8c9e83970f7adc63ee4d019bd51fcafe2aa`
- Historical `artifacts/phase-4/release-manifest.json` remains untouched.

---

## 2. Diff Panel Initial Selection Fix (Phase 1)

- **Root Cause & Fix:**
  - Added pure selection helpers in `apps/desktop/src/services/rightPanelSelection.ts` (`pickPrimaryModifiedFilePath`, `resolveRightPanelSelection`).
  - Updated `apps/desktop/src/kryth/KrythExecutionView.tsx` (`userSelectedTabRef`, `ensureTab`, `changedFiles`, and `artifactCalls` effects) so:
    1. Modified source files are prioritized over `artifact.md` when auto-opening or resolving initial diff selection.
    2. Empty artifacts never steal focus when genuine modified files exist.
    3. User-selected tabs (`userSelectedTabRef`) are preserved across streaming updates and `ensureTab` updates content in place without resetting tab focus.
- **Unit Verification (`apps/desktop`):**
  - `npm run type-check`: **PASSED** (0 errors)
  - `npm test` (`vitest run`): **PASSED** (`Test Files 2 passed (2)`, `Tests 9 passed (9)` including 5 cases in `rightPanelSelection.test.ts`)
- **Live CUA Verification (`kryth-desktop.exe`):**
  - Submitted a prompt creating/updating `artifact.md` via `update_artifact` alongside edits to `helper_phase6.py` and `helper_phase6_test.py` in isolated workspace `p153_portfolio_reverify`.
  - Opening the diff panel focused **`helper_phase6.py`** (showing `@@ -1,2 +1,6 @@` unified diff) instead of `artifact.md`.
  - Evidence: `artifacts/phase-6/cua/05_diff_panel_helper_phase6.png`.

---

## 3. Browser Wrapper Certification (Phase 2)

- Full report: [kryth-browser-wrapper-certification.md](file:///c:/Users/navadeep/Documents/projects/kryth/docs/kryth-browser-wrapper-certification.md).
- Test suite: `.venv\Scripts\python.exe -m pytest -v tests/tool_certification/test_browser_wrappers.py` -> **4 passed in 5.80s** (0 failed, 0 skipped).
- Certified wrappers:
  - `browser_setup`: missing manager, fresh `ensure_ready`, fast-path reuse, error propagation.
  - `browser_autonomous_task`: invalid params, missing manager/internal tool fail-closed, Workflow B execution, cancellation + reuse.
  - `browser_execute_plan`: missing manager, Workflow C multi-step plan, Workflow D two-tab isolation (`tab-A` vs `tab-B`), timeout failure, Workflow E cancellation + reuse.
- **Scope Note:** `bsk` CLI / Chrome extension is not installed on this host, so external `bsk` MCP transport was verified via a protocol-accurate async stub while internal WebView2 browser execution was verified live in `kryth-desktop.exe`.

---

## 4. Mid-Turn Pause/Resume Architectural Decision (Phase 3)

- Inspected `agent/agent.py`, `kryth/bridge/protocol.py`, and `kryth/bridge/service.py`.
- **Finding:** KRYTH supports:
  - **Stop agent (`interrupt` / `agent_cancel`)**: cancels `self._turn_task` and pending user/MCP-auth futures cleanly.
  - **Session Resume (`resume_session` / `switch_session`)**: reloads a persisted session record.
  - **Browser task pause/resume (`pause_browser_task` / `resume_browser_task` / `set_browser_paused`)**: scoped to browser automation tasks only.
- **Decision:** Mid-turn general **Agent Pause/Resume** is **not** architecturally implemented in `Agent.run_turn`. Adding a superficial UI button would violate product truthfulness. Stop + Session Resume remain the supported and accurately labeled controls; mid-turn Agent Pause/Resume is deferred as a separate future feature if explicitly approved.

---

## 5. Complete Regression Results (Phase 4)

| Suite | Command | Result |
|---|---|---|
| Frontend Type Check | `npm run type-check` (in `apps/desktop`) | **PASS** (0 errors) |
| Frontend Unit Tests | `npm test` (in `apps/desktop`) | **PASS** (`2 passed (2)`, `9 passed (9)`) |
| Frontend Production Build | `npm run build` (in `apps/desktop`) | **PASS** (`dist/assets/index-DjLJro3I.js 959.89 kB`) |
| Rust Library Tests | `cargo test --lib` (in `apps/desktop/src-tauri`) | **PASS** (`103 passed; 0 failed; 0 ignored`) |
| Python Test Suite (including Workspace Security & Tool Certification) | `.venv\Scripts\python.exe -m pytest -v --tb=short tests/` | **PASS** (`29 passed, 1 skipped in 69.03s`; skipped `test_browser_actions_workflow_b_and_cleanup` requires `bsk` CLI) |
| Default Pytest Run | `.venv\Scripts\python.exe -m pytest -q --tb=short` | **PASS** (`29 passed, 1 skipped in 75.72s`) |

---

## 6. Production Release Build & Artifacts (Phase 5 & 9)

- Built production sidecar via `scripts/build_desktop_bridge.ps1` (`86,260,916` bytes; `--describe` smoke test passed: `serviceName=kryth-bridge protocol=1.0`).
- Built Tauri release binary & NSIS installer via `npm run tauri:build` (`4m 35s` release compile).
- Staged immutable RC artifacts in `artifacts/phase-6/rc/`:

| Artifact | Size (bytes) | SHA-256 |
|---|---|---|
| `KRYTH_0.1.0_x64-setup.exe` | `96277977` | `1ea0876d0d0e717e33b7a77404d1fde19128b280784a96c90f3d0c5777f0da99` |
| `kryth-bridge-x86_64-pc-windows-msvc.exe` | `86260916` | `d8b018752df7e3a0781222c7aee8684161825622f55db2a1fe08b47e35d1c8c2` |
| `kryth-desktop.exe` | `18508288` | `25d7de08deab83bcd1d3a2f979e9c387c6a334ccbec4f528fe18ab61b376550c` |

- Manifests generated:
  - `artifacts/phase-6/rc/SHA256SUMS.txt`
  - `artifacts/phase-6/rc/release-manifest.json`

---

## 7. NSIS Installer & Packaged CUA Certification (Phase 6, 7, 8)

All tests executed against the installed `KRYTH_0.1.0_x64-setup.exe` in a path containing spaces (`%LOCALAPPDATA%\KRYTH Test Install`) using `cua-driver 0.85.0` in isolated background UIA mode:

| Check | Outcome | Evidence |
|---|---|---|
| Silent NSIS install to path with spaces | **PASS** (`ExitCode=0`, `kryth-desktop.exe`, `binaries/`, `_up_/`, `uninstall.exe`) | Installer output |
| Native startup & sidecar readiness | **PASS** (`Tauri setup: 617ms`, `react_mounted: 798ms`, `bridge /health: 4887ms`, `composer_interactive: 6048ms`) | `startup.log`, `01_startup_splash.png`, `02_workspace_ready.png` |
| Multi-file creation & Python execution | **PASS** (`helper_phase6.py` + `helper_phase6_test.py`, `Task completed · 23,961 tokens`) | `03_multi_file_completed.png` |
| Live WebView2 navigation & tab switching | **PASS** (`https://example.com/` loaded `Example Domain`, `New tab` created, switched back cleanly) | `04_webview2_example_domain.png` |
| Diff panel initial selection (`artifact.md` + 2 edited `.py` files) | **PASS** (Diff panel focused `helper_phase6.py`, not `artifact.md`) | `05_diff_panel_helper_phase6.png` |
| Mid-turn `Stop agent` cancellation | **PASS** (Cancelled running 20s Python sleep script cleanly) | `06_cancelled_turn.png` |
| Clean window close & orphan check | **PASS** (`OrphansAfterClose=0`) | Process check |
| NSIS upgrade-in-place | **PASS** (`UpgradeExit=0`) | Installer output |
| NSIS silent uninstall & user data preservation | **PASS** (`UninstallExit=0`, `InstallDirExists=False`, `UserDataPreserved=True`) | Uninstaller check |
| Workspace security regression (20 Windows cases) | **PASS** (3/3 pytest functions covering `SEC-01`..`SEC-20` in `tests/agent-reliability/security/test_workspace_security.py`) | Pytest output |

---

## 8. Final Certification Decision

- **Status:** **READY FOR RELEASE (Phase 6 RC `0.1.0`)**
- All automated frontend, Rust, Python security/tool/wrapper suites, production packaging, NSIS install/upgrade/uninstall flows, and live `cua-driver` desktop workflows passed without regression.
