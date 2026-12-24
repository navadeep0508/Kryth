# KRYTH Phase 4 — Release Audit

## 1. Git & Build State

- **Branch:** `feat/kryth-unified-agent-ui`
- **Base Commit:** `27ff62d1a47f6e76577bb225e666af82833dfad5`
- **Preserved Phase 1–3 Changes:**
  - Startup & TTI: `agent/__init__.py`, `kryth/bridge/__init__.py`, `kryth/bridge/server.py` (`.acl_hardened` + non-blocking WS dispatch), `utils/paths.py` & `utils/text.py` (lazy `docx` & `tiktoken`), `apps/desktop/src-tauri/src/lib.rs` (`startupTrace` milestones), `apps/desktop/src-tauri/src/sidecar/mod.rs` (25ms adaptive health poll), `apps/desktop/src/services/{startupTrace,krythClient,krythStore,useKrythLifecycle}.ts`, `apps/desktop/src/kryth/{KrythApp,KrythExecutionView}.tsx`.
  - Security & Reliability Fixes: `tools/registry.py` & `safety/approval.py` (`outside_paths` fail-closed enforcement), `tools/core/test_runner.py` (`_resolve_python_executable()` for frozen PyInstaller sidecar).
- **Existing Release Artifacts on Disk (Pre-Phase 4 Regression):**
  - `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe`
  - `apps/desktop/src-tauri/target/release/kryth-desktop.exe`
  - `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe`

## 2. Phase 4 Hardening Scope

No new product features will be added. Phase 4 independently verifies:
1. Phase 3 result reconciliation (`docs/kryth-phase4-result-reconciliation.md`).
2. 20-case Windows workspace-boundary security regression (`tests/agent-reliability/security/`).
3. 10-case WebSocket cancellation & approval regression (`W01–W10`).
4. NVIDIA NIM (`nvidia/nemotron-3.5-super-vl-120b-a12b`) latency/timeout & retry-safety audit.
5. PyInstaller `--onefile` startup overhead investigation.
6. Real NSIS installer (`KRYTH_0.1.0_x64-setup.exe`) fresh install, upgrade, missing-sidecar, uninstall & reinstall validation in an isolated directory.
7. Full release candidate rebuild + final regression + SHA-256 `release-manifest.json`.
