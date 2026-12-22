# KRYTH Desktop — M8 End-to-End Acceptance Report

Date: 2026-11-28  
Branch: `feature/desktop`

Status legend:
- `PASS` — Directly executed and observed in this environment.
- `FAIL` — Executed and failed.
- `UNVERIFIED` — Not directly executed in this session (e.g., interactive GUI clicking/screenshots or packaged NSIS installer).
- `UNSUPPORTED` — Not supported in the current environment/build.

---

## 1. Windows Environment

- OS: Windows (x64)
- Node.js: `v24.14.1`, npm: `11.11.0`
- Python: `3.14` (`python -m kryth`)
- Rust/Cargo: offline test & Clippy verified

## 2. Application Versions

- Desktop shell: `kryth-desktop` `0.1.0` (Tauri 2 + React `19.3.1` + Vite `8.4.0` + Vitest `5.1.2` + Zod `4.6.7`)
- Python bridge: `kryth-bridge` `0.0.45`, protocol `"1.0"`

## 3. Provider and Model Tested

- Provider: `nvidia`
- Model: `nvidia/nemotron-3.5-super-vl-120b-a12b`
- Approval policy: `on_request`
- Credential handling: API key present in local KRYTH config; never logged or printed. Bridge `serviceToken` stays in Rust memory and is never returned in `BridgeInfo`, Tauri events, or WebSocket URLs.

## 4. Workspace Test Results

| Check | Status | Evidence |
|---|---|---|
| Open Workspace A (disposable temp dir) | `PASS` | `python -m kryth.bridge --ws --gui-launch` ready in `6.20s` (`127.0.0.1:61215`, PID `11008`), `session_ready` (`sid=f37b660f`). |
| Switch to Workspace B (disposable temp dir) | `PASS` | Separate bridge instance for Workspace B returned `session_ready` with `cwd=ws_b` and distinct `sid=ca6ad1ca`. |
| Frontend workspace-switch reset | `PASS` | `App.tsx` resets `bridgePort` (`0`) and `useBridgeStore` (`messages`, `sessionId`, `pendingApproval`) before `start_bridge` on `cwd` change. |
| Interactive folder picker & GUI re-click | `UNVERIFIED` | `npm run tauri:dev` launched with `VITE_CWD`; interactive mouse/dialog clicking in WebView2 not automated here. |

## 5. Real Model Streaming Evidence

- **Prompt**: `"Read app.py using the read_file tool and explain what greet() does in one sentence."`
- **Status**: `PASS` (bridge WebSocket against real `nvidia` provider)
- **Observed events**: `agent_start`, `tool_call_start`, `tool_call_complete`, `reasoning_delta`, `reasoning_complete`, `text_delta` (9 chunks), `text_complete`, `usage`, `context_budget`, `agent_end` in `5.69s`.
- **Single-turn latency probe**: `"Reply with exactly: OK"` -> `agent_start` at `+1.13s`, first `text_delta` at `+3.10s`, `text_complete` / `agent_end` at `+3.16s`.

## 6. Tool Execution Evidence

| Tool | Status | Evidence |
|---|---|---|
| `read` (`read_file`) | `PASS` | Executed on disposable `app.py`, `tool_call_complete` `success=True`. |
| `edit` (`edit_file`) | `PASS` | Added `farewell(name: str) -> str` to disposable `app.py` (`3.34s`), `has_diff=True`, file updated on disk. |
| `bash` (`shell`) | `PASS` | Executed `python -c "import sys; print('OUT_LINE'); print('ERR_LINE', file=sys.stderr)"` after approval (`exit_code=0`, `success=True`). |
| Concurrent tools | `UNVERIFIED` | Covered in Python unit/integration suites; not triggered concurrently in live model prompt. |

## 7. Approval Verification

- **Root cause fixed in M8**: `apps/desktop/src/bridge/client.ts` previously sent `{ call_id, approved }` for `approval_response`, whereas `kryth/bridge/service.py` requires `{ request_id, action }` (`"allow_once" | "allow_session" | "reject" | "cancel"`). Updated `ApprovalRequestData`, `KrythBridgeClient.approvalResponse`, and `ApprovalDialog.tsx` to match `request_id` and `action`, plus added `description` and `diff` previews.
- **Reject enforcement**: `PASS` — Prompted to create `should_not_exist.txt`; received `approval_request`, sent `action: "reject"`, received `approval_resolved` (`approved: False`), and confirmed `should_not_exist.txt` was **not** created on disk.
- **Approve enforcement**: `PASS` — Sent `action: "allow_once"` for `bash` command; command executed and returned `exit_code=0`.

## 8. Workspace Isolation Results

- `PASS` (backend + frontend state): Switching from Workspace A (`sid=f37b660f`) to Workspace B (`sid=ca6ad1ca`) produced a distinct session ID and working directory. `App.tsx` resets `bridgePort` and `useBridgeStore` on `cwd` change so pending approvals or messages from A cannot leak into B.

## 9. Session Persistence Results

- `PASS`: Resumed Workspace A (`--resume f37b660f`) in a new bridge process; `session_ready` matched `sid=f37b660f`, and `get_session_history` returned `ok=True` with `total_messages=16`.

## 10. Bridge Reliability Results

- **Rust live sidecar test (`live_python_sidecar_auth_streaming_disconnect_and_reconnect`)**: `PASS` — Verified `/health` identity & token check, rejection of wrong `x-kryth-service-token`, authenticated WS handshake, `session_ready` & `command_result` streaming, disconnect/reconnect, `Disconnected` notification on process termination, and discovery cleanup.
- **Packaged sidecar binary**: `UNVERIFIED` — `kryth-bridge` external binary is not built/bundled in dev; `tauri:dev` uses the `python -m kryth.bridge` fallback.

## 11. Shutdown and Process Cleanup

- `PASS`: Launched real `npm run tauri:dev` (`kryth-desktop.exe` PID `12748`), which spawned `python -m kryth.bridge` PID `16208` on `127.0.0.1:61622`, wrote `bridge.discovery.json` in `C:\Users\navadeep\AppData\Local\com.kryth.desktop`, and reported `activeClients: 1` on `/health`. Closing `kryth-desktop.exe` cleanly terminated `python.exe` PID `16208` and removed `bridge.discovery.json` with zero orphan processes.

## 12. Automated Test Results

| Suite | Command | Result |
|---|---|---|
| Rust format | `cargo fmt -- --check` (in `apps/desktop/src-tauri`) | `PASS` |
| Rust unit + live sidecar | `cargo test --offline` (in `apps/desktop/src-tauri`) | `PASS` (18 passed, 0 failed) |
| Rust Clippy | `cargo clippy --offline --all-targets -- -D warnings` | `PASS` (0 warnings) |
| Desktop TypeScript | `npm run type-check` (in `apps/desktop`) | `PASS` |
| Desktop Vitest | `npm test` (in `apps/desktop`) | `PASS` (4 files, 10 tests) |
| Desktop Production Build | `npm run build` (in `apps/desktop`) | `PASS` (`tsc -b && vite build`) |
| Python bridge contract | `python -m pytest tests/test_desktop_bridge_contract.py -q --tb=short` | `PASS` (1 passed) |
| Python non-browser suite | `python -m pytest --ignore=tests/test_browser_manager.py --ignore=tests/test_browser_orchestrator.py --ignore=tests/test_browser_reliability.py -q --tb=short` | `PASS` (445 passed, 1 skipped in 28.25s) |
| Python browser tests | `tests/test_browser_*.py` | `UNVERIFIED` (skipped/excluded in sandbox) |
| TUI tests | `bun test` (in `tui/`) | `UNVERIFIED` (`bun` not on `PATH` in this shell) |

## 13. Performance Measurements

- Sidecar cold startup to `/health` ready: `5.53s` – `8.97s` across observed runs.
- First model `agent_start`: `+1.13s`; first `text_delta`: `+3.10s`; turn completion: `3.16s` – `5.83s`.

## 14. Screenshots

- `UNVERIFIED` — No GUI screenshot capture tool is available in this headless/terminal environment.

## 15. Remaining Limitations

1. Live interactive WebView2 UI clicking/typing/scrolling and screenshots in the running `kryth-desktop.exe` window are `UNVERIFIED` (verified via Rust/Python bridge + `tauri:dev` process/health/shutdown logs).
2. Packaged NSIS installer and bundled `kryth-bridge` sidecar binary (`externalBin`) are `UNVERIFIED`.
3. `tests/test_browser_*.py` and `tui/` `bun test` were not completed in this shell.
