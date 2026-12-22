# KRYTH Desktop — M10.2 Final Release Report

Date: 2026-11-28

## 1. Executive Summary

`PARTIALLY COMPLETE`

M10.2 resolved the `currentUser` NSIS installation mode decision, rebuilt `KRYTH_0.1.0_x64-setup.exe`, installed Bun `1.4.5` in an isolated `%TEMP%` directory to execute the `tui/` test suite (`27 pass, 2 fail`), documented Authenticode code-signing readiness, and hardened `.github/workflows/desktop-windows-release.yml`. Clean Windows VM installation/uninstall, interactive WebView2 GUI acceptance/screenshots, the 2 `tui/` test failures, and Authenticode code signing remain unresolved.

## 2. Git and Artifact Information

- **Branch:** `feature/desktop`
- **Git status:** Clean relative to M6–M10.2 desktop/docs/TUI/workflow work (no destructive Git commands used; all user modifications preserved).
- **Version:** `0.1.0` (`kryth-desktop`) / `0.0.45` (`kryth-bridge`)
- **Installer path:** `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe` (`48,450,886` bytes, `46.21 MiB`)
- **Installer SHA-256:** `65817b93471805eeae0225e3e22cc2b96bee53f80ad967e722a5a5bb2688bb2e`
- **Bridge SHA-256:** `2dec360646066e556c528ac671c1ecc525dde863bb8fcf47a5f27d760d00ffc5` (`46,568,596` bytes, `44.41 MiB`)
- **Desktop executable SHA-256:** `5aec5b1b70cd9a6a0969cfeba3e5995f78859b78ddba5a2137f0d51e3808a216` (`8,623,616` bytes, `8.22 MiB`)

## 3. Automated Test Results

| Suite | Command | Result | Status |
|---|---|---|---|
| Tauri NSIS build (`currentUser`) | `npm run tauri:build` (in `apps/desktop`) | `PASS` (`KRYTH_0.1.0_x64-setup.exe` `46.21 MiB`) | Fresh in M10.2 |
| TUI Bun tests | `bun test` (in `tui/`, Bun `1.4.5`) | `27 pass, 2 fail` (135 assertions, 3 files, `2.42s`) | Fresh in M10.2 |
| Python full suite (incl. 54 browser tests) | `python -m pytest -q --tb=short` | `499 passed, 1 skipped` (`31.22s`) | Inherited from M10.1 (Python unchanged) |
| Rust fmt, tests, Clippy | `cargo fmt -- --check; cargo test --offline; cargo clippy --offline --all-targets -- -D warnings` | `18 passed, 0 failed`, `0 warnings` | Inherited from M10.1 (Rust unchanged) |
| Desktop frontend | `npm run type-check; npm test; npm run build` | `4 files, 10 tests passed`, built in `1.25s` | Inherited from M10.1 (React/TS unchanged) |

## 4. TUI Test Results

- **Bun version:** `1.4.5` (installed isolated in `%TEMP%\bun-isolated\bun-windows-x64\bun.exe`)
- **Command:** `bun test` (in `tui/`)
- **Result:** `27 pass, 2 fail` across 3 files (`135 expect()` calls, `2.42s`):
  - `tui/tests/phase4_streaming.test.tsx:269`: `spinner frame progression and elapsed timer formatting` (`Expected: 4`, `Received: 1`)
  - `tui/tests/tui.test.tsx:698`: `approval_request syncs tool status to awaiting_approval and approval_resolved restores it` (`Expected: "Running bash..."`, `Received: "Running ls"`)

## 5. Windows Installation Mode

- **Selected mode:** `currentUser` (`apps/desktop/src-tauri/tauri.conf.json`)
- **Reasoning:** Avoids Administrator UAC prompts, installs to `%LOCALAPPDATA%\Programs\KRYTH\`, and matches per-user `%LOCALAPPDATA%` discovery/session storage. Documented in `docs/M10_2_WINDOWS_INSTALLATION_MODE.md`.

## 6. Code Signing

- **Certificate availability:** None in this environment.
- **Actual signature verification:** `Get-AuthenticodeSignature` reports `NotSigned` for `kryth-desktop.exe`, `kryth-bridge-x86_64-pc-windows-msvc.exe`, and `KRYTH_0.1.0_x64-setup.exe`.
- **CI readiness:** `.github/workflows/desktop-windows-release.yml` supports protected-secret Authenticode signing (`WINDOWS_SIGNING_CERT_PFX_BASE64` + `WINDOWS_SIGNING_CERT_PASSWORD`). Documented in `docs/M10_2_WINDOWS_CODE_SIGNING.md`.

## 7. Clean Windows VM Acceptance

- **Environment:** Developer Windows 11 Home Single Language (`10.0.26200`, 64-bit, `15.41 GB` RAM); **no clean Windows VM available** in this session.
- **Status:** `BLOCKED` — Clean-machine install, first-launch, real model request in installed app, uninstall, and reinstall must be executed on a clean Windows VM using `docs/M10_MANUAL_GUI_ACCEPTANCE.md`.

## 8. Interactive GUI Acceptance

- **Status:** `UNVERIFIED` — No GUI screenshot or mouse/keyboard automation tool is available in this headless terminal session. No screenshots were fabricated under `docs/evidence/m10_2/`.

## 9. Security and Lifecycle

- Release builds enforce bundled `kryth-bridge` (`#[cfg(not(debug_assertions))]`) without silent system Python fallback.
- `x-kryth-service-token` remains in Rust memory only; never passed in URLs, `BridgeInfo`, or React state.
- `AppState` and `SidecarManager` clean up child processes and `bridge.discovery.json` on `stop_bridge` and `RunEvent::Exit`.

## 10. Remaining Blockers

1. Clean Windows VM installation, first-launch, real model/tool/approval flow, uninstall, and reinstall of `KRYTH_0.1.0_x64-setup.exe`.
2. Interactive WebView2 GUI acceptance and screenshots (`docs/evidence/m10_2/`).
3. Two failing `tui/` Bun tests (`phase4_streaming.test.tsx:269` and `tui.test.tsx:698`).
4. Windows Authenticode code-signing certificate for public SmartScreen-clean distribution.

## 11. Final Release Decision

`NOT READY FOR V1.0 RELEASE CANDIDATE` — The `currentUser` NSIS installer (`46.21 MiB`) and standalone sidecar (`44.41 MiB`) are built and hashed, and Python (`499 passed`), Rust (`18 passed`), and desktop frontend (`10 passed`) suites pass, but clean Windows VM acceptance, interactive GUI screenshots, 2 `tui/` Bun test failures, and Authenticode code signing remain open.

---

### Follow-up (2026-11-28, M10.3)

- Resolved both `tui/` Bun test failures (`29 pass, 0 fail`, `142 expect()` in `1.51s` on Bun `1.4.5`); see `docs/M10_3_TUI_FAILURE_ANALYSIS.md` and `docs/M10_3_FINAL_RELEASE_REPORT.md`. Clean Windows VM acceptance, interactive GUI screenshots, and Authenticode signing remain open.
