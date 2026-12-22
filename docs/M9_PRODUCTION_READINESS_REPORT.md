# KRYTH Desktop — M9 Production Readiness & Release Validation Report

Date: 2026-11-28  
Branch: `feature/desktop`  
Target: `x86_64-pc-windows-msvc`

Status legend:
- `PASS` — Directly executed and observed in this environment.
- `UNVERIFIED` — Not directly executed in this session (e.g., interactive GUI clicking/screenshots, packaged NSIS installer, or missing runtime tools).
- `BLOCKED` — Blocked by missing packaging/runtime prerequisites in the current environment.

---

## 1. Interactive Windows Acceptance (Phase 1)

- **Headless/terminal environment limitation**: No interactive GUI mouse/keyboard automation or screenshot capture tool is available for native WebView2 windows in this session.
- **Tauri runtime launch & shutdown**: Verified via `npm run tauri:dev` (`kryth-desktop.exe` -> `python -m kryth.bridge`, `/health` `activeClients: 1`, clean shutdown).
- **Interactive UI clicking, diff viewing, scrolling, and screenshots**: `UNVERIFIED`.

## 2. Packaged Runtime & Installer (Phase 2)

- **Rust release binary (`cargo build --release --offline`)**: `PASS` (`Finished release profile [optimized]`).
- **Missing-runtime error handling**: Improved `SidecarManager::start` in `apps/desktop/src-tauri/src/sidecar/mod.rs` to surface both the bundled `kryth-bridge` sidecar spawn error and the `python` fallback error when neither runtime is available.
- **Bundled `kryth-bridge` `externalBin` & NSIS installer**: `BLOCKED` / `UNVERIFIED` — `PyInstaller` (`No module named PyInstaller`) and `makensis` (NSIS) are not installed in this environment, and `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` has not been built yet. Consequently, clean-machine installation, install-without-Python, upgrade, and uninstall remain `UNVERIFIED`.

## 3. Concurrent Execution & Cancellation (Phase 3)

Verified against a disposable workspace and live `python -m kryth.bridge --ws --gui-launch` + `nvidia/nemotron-3.5-super-vl-120b-a12b`:

| Check | Status | Evidence |
|---|---|---|
| Request/response correlation | `PASS` | Back-to-back `get_session_history` (`id="corr-1"`) and `get_state` (`id="corr-2"`) returned `command_result` and `state_snapshot` with exact matching `request_id`. |
| Multi-file & large-file tool execution | `PASS` | Prompt reading `a.py`, `b.py`, and `large.txt` (~52 KB) executed 4 tool calls (`starts=4`, `completes=4`, `unique_call_ids=True`). |
| User cancellation (`interrupt`) | `PASS` | Sending `interrupt` (`id="int-1"`) during an active prompt terminated the turn cleanly with `agent_end` (`interruption_type="USER_CANCELLED"`). |

## 4. Regression Testing (Phase 4)

| Suite | Command | Result |
|---|---|---|
| Rust fmt | `cargo fmt -- --check` (in `apps/desktop/src-tauri`) | `PASS` |
| Rust unit + live sidecar | `cargo test --offline` (in `apps/desktop/src-tauri`) | `PASS` (18 passed, 0 failed) |
| Rust Clippy | `cargo clippy --offline --all-targets -- -D warnings` | `PASS` (0 warnings) |
| Rust release build | `cargo build --release --offline` | `PASS` |
| Desktop TypeScript | `npm run type-check` (in `apps/desktop`) | `PASS` |
| Desktop Vitest | `npm test` (in `apps/desktop`) | `PASS` (4 files, 10 tests) |
| Desktop Production Build | `npm run build` (in `apps/desktop`) | `PASS` |
| Python bridge contract | `python -m pytest tests/test_desktop_bridge_contract.py -q --tb=short` | `PASS` (1 passed) |
| Python non-browser suite | `python -m pytest --ignore=tests/test_browser_*.py -q --tb=short` | `PASS` (445 passed, 1 skipped) |
| Python browser tests | `tests/test_browser_manager.py`, `test_browser_orchestrator.py`, `test_browser_reliability.py` | `UNVERIFIED` (excluded to avoid sandbox Playwright hang) |
| TUI Bun tests | `bun test` (in `tui/`) | `BLOCKED` (`bun` is not installed on this machine) |

## 5. Security & Reliability Audit (Phase 5)

- **Native auth boundary**: `x-kryth-service-token` is read in Rust from `bridge.discovery.json` and sent in WebSocket/HTTP headers only; `BridgeInfo` and `BridgeTransportMessage` never serialize `serviceToken` or put it in URLs. Wrong tokens are rejected (verified in `live_python_sidecar_auth_streaming_disconnect_and_reconnect`).
- **Approval enforcement**: Enforced in Python (`KrythService._handle_approval_response`) using `request_id` and `action`; rejected commands do not execute. Workspace switches reset `bridgePort` and `useBridgeStore` in `App.tsx`.
- **File-system boundaries**: Verified by Rust `workspace::tests::test_blocks_path_traversal` and optimistic write conflict detection (`test_write_rejects_external_modification`).

## 6. Performance Measurements (Phase 6)

Measured on Windows `x86_64` against disposable temp repositories (`n=3` for bridge boot/shutdown):

- **Bridge cold boot to `/health` ready (`n=3`)**: `[7.46s, 7.95s, 4.62s]`, average **`6.68s`**.
- **Bridge clean shutdown (`n=3`)**: `[0.009s, 0.011s, 0.008s]`, average **`0.009s`**.
- **WebSocket reconnect + `session_ready`**: **`0.002s`**.
- **Multi-tool model turn (`a.py`, `b.py`, `large.txt`)**: `agent_start` at `4.58s`, first `text_delta` at `13.98s`, total turn `15.07s`.

## 7. Release Gate Decision

**Status:** `NOT RELEASE-CANDIDATE READY` (see blockers below).

Remaining gates required before v1.0 release candidate sign-off:
1. Build and bundle `kryth-bridge-x86_64-pc-windows-msvc.exe` via PyInstaller (or equivalent) and configure `bundle.externalBin` in `apps/desktop/src-tauri/tauri.conf.json`.
2. Build the NSIS installer (`npm run tauri:build`) and verify clean-machine install, launch without system Python, real model/approval flow, restart, upgrade, and uninstall.
3. Run interactive Windows GUI acceptance (with screenshots) and complete `tests/test_browser_*.py` + `tui/` `bun test` in a machine/CI environment with Bun and Playwright available.
