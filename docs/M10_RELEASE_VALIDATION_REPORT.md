# KRYTH Desktop — M10 Release Validation Report

Date: 2026-11-28  
Branch: `feature/desktop`  
Target: `x86_64-pc-windows-msvc`

---

## 1. Executive Summary

**Status:** `PARTIALLY COMPLETE`  
**Release Decision:** `NOT READY FOR V1.0 RELEASE CANDIDATE`

KRYTH Desktop now has a working standalone PyInstaller sidecar (`kryth-bridge-x86_64-pc-windows-msvc.exe`), Tauri `externalBin` bundling, a generated Windows NSIS installer (`KRYTH_0.1.0_x64-setup.exe`, `46.21 MiB`), and a reproducible CI release workflow (`.github/workflows/desktop-windows-release.yml`). Clean-machine VM installation, interactive WebView2 GUI acceptance, and browser/Bun TUI suites remain unverified in this environment.

---

## 2. Build Artifacts

| Artifact | Path | Size | Architecture / Version |
|---|---|---|---|
| Standalone Python bridge | `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` | `44.41 MB` | `x86_64-pc-windows-msvc`, `kryth 0.0.45`, PyInstaller `6.22.3` (CPython `3.14.10`) |
| Tauri desktop binary | `apps/desktop/src-tauri/target/release/kryth-desktop.exe` | Release binary | `x86_64-pc-windows-msvc`, `0.1.0` |
| Windows NSIS installer | `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe` | `46.21 MiB` | `x64` NSIS `3.13` (`perMachine`) |

---

## 3. Test Results

| Test | Exact Command | Result | Evidence | Environment |
|---|---|---|---|---|
| Standalone bridge build & `--describe` | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/build_desktop_bridge.ps1` | `PASS` | Built `44.41 MB` exe; `serviceName=kryth-bridge protocol=1.0` | Windows 11, isolated `uv` venv |
| Standalone bridge end-to-end | `python m10_packaged_bridge_test.py` | `PASS` | Ready in `5.15s`, bad token `HTTP 401`, `/health`, WS `session_ready`, `get_session_history`, real model `glob`/`read` (`agent_end`), shutdown `0.286s` | Windows 11, no `PYTHONPATH` |
| Tauri release + NSIS installer | `npm run tauri:build` (in `apps/desktop`) | `PASS` | Built `kryth-desktop.exe` and `KRYTH_0.1.0_x64-setup.exe` (`46.21 MiB`) | Windows 11 |
| Rust fmt, tests, Clippy | `cargo fmt -- --check`, `cargo test --offline`, `cargo clippy --offline --all-targets -- -D warnings` | `PASS` | 18 passed, 0 warnings | Windows 11 |
| Desktop frontend | `npm run type-check`, `npm test`, `npm run build` | `PASS` | 4 files, 10 tests passed; `vite build` succeeded | Windows 11 (verified in M8; unchanged) |
| Python non-browser suite | `python -m pytest --ignore=tests/test_browser_*.py -q --tb=short` | `PASS` | 445 passed, 1 skipped | Windows 11 (verified in M8/M9) |
| Clean Windows VM install / uninstall | — | `UNVERIFIED` | No isolated clean Windows VM available in this session | — |
| Interactive WebView2 GUI acceptance | — | `UNVERIFIED` | No GUI automation/screenshot tool in terminal session | — |
| Python browser tests | `tests/test_browser_*.py` | `UNVERIFIED` | Excluded to avoid sandbox Playwright hang | — |
| TUI Bun tests | `bun test` (in `tui/`) | `BLOCKED` | `bun` is not installed on this machine | — |

---

## 4. Clean Machine vs Developer Machine Separation

- All automated builds and standalone-sidecar tests ran on the developer Windows 11 machine.
- `m10_packaged_bridge_test.py` ran `kryth-bridge-x86_64-pc-windows-msvc.exe` with `PYTHONPATH` stripped and `cwd` in a disposable temp directory, proving the executable does not depend on the repo checkout or `PYTHONPATH`.
- Clean-machine installation without system Python/Node/Rust (`KRYTH_0.1.0_x64-setup.exe` in a fresh VM) remains `UNVERIFIED`.

---

## 5. Performance Comparison (M9 vs M10)

| Metric | M9 (dev `python -m kryth.bridge`) | M10 (standalone PyInstaller `--onefile`) |
|---|---|---|
| Bridge cold startup to `/health` ready | `6.68s` avg (`n=3`) | `5.15s` (`n=1`) |
| Clean shutdown | `0.009s` avg (`n=3`) | `0.286s` (`taskkill /T /F` + process exit) |

---

## 6. Security Review

- `#[cfg(not(debug_assertions))]` in `apps/desktop/src-tauri/src/sidecar/mod.rs` enforces the bundled `kryth-bridge` sidecar in production and refuses silent fallback to system `python`.
- `x-kryth-service-token` remains in Rust memory only; never passed in URLs, `BridgeInfo`, or React state.
- `apps/desktop/.gitignore` excludes `src-tauri/binaries/*.exe` from Git.

---

## 7. Remaining Blockers for v1.0 Release Candidate

1. Install and verify `KRYTH_0.1.0_x64-setup.exe` on a clean Windows VM (no Python/Node/Rust), including first launch, real model request, approval/rejection, restart, uninstall, and reinstall.
2. Complete interactive Windows GUI acceptance (`docs/M10_MANUAL_GUI_ACCEPTANCE.md`) with screenshots.
3. Run `tests/test_browser_*.py` and `tui/` `bun test` in an environment with Playwright and Bun installed.
4. Decide whether `installMode` in `apps/desktop/src-tauri/tauri.conf.json` should be `currentUser` (no UAC prompt) vs `perMachine` (requires Administrator) and configure code signing before public distribution.
