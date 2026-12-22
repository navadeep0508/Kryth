# Phase 4: Supervised CUA Driver MCP Runtime Integration — Final Report

**Branch:** `feature/desktop`  
**Date:** 2026-12-11  
**Author:** Claude Code (agent)  
**Status:** Complete — no commits, no resets, no stashes, no discards

---

## Executive Summary

Phase 4 implemented `tools/computer_use/mcp_runtime.py` — a dedicated CUA Driver MCP stdio runtime manager — and integrated it with `ComputerUseTool` via `set_dispatcher(runtime.dispatch)`. The architecture decision to **RETAIN MCP stdio** (do not migrate to embedded Python SDK or UniFFI FFI) was upheld. Python owns the `cua-driver mcp` subprocess lifecycle; Rust/Tauri forwards only. KRYTH's `ApprovalManager` remains the authoritative gate for all mutating actions.

**Full test suite: 1147 passed, 0 failed, 4 skipped** (with `PYTHONPATH=.`). No regressions.

---

## 1. What Was Implemented

### 1.1 New File: `tools/computer_use/mcp_runtime.py`

Contains:

| Component | Purpose |
|-----------|---------|
| `McpRuntimeError` (dataclass) | Structured error with code, message, retryable, category |
| Error code constants | `ERR_BINARY_NOT_FOUND`, `ERR_SUBPROCESS_START_FAILED`, `ERR_MCP_INITIALIZE_FAILED`, `ERR_MCP_TOOLS_LIST_FAILED`, `ERR_REQUIRED_TOOL_MISSING`, `ERR_ACTION_CALL_FAILED`, `ERR_ACTION_TIMEOUT`, `ERR_CALLER_CANCELLED`, `ERR_PROCESS_TERMINATED`, `ERR_MALFORMED_RESPONSE`, `ERR_BRIDGE_SHUTDOWN`, `ERR_SHUTDOWN_ORPHAN`, `ERR_UNKNOWN` |
| `locate_cua_driver_binary()` / `locate_cua_driver_binary_with_tried()` | Locates `cua-driver` binary via `CUA_DRIVER_BIN` env, system PATH, or bundled wheel binary |
| `McpStdioClient` | Minimal MCP client over stdio: start subprocess, initialize handshake, tools/list discovery, tools/call with request-id correlation and timeouts, liveness monitoring, graceful shutdown without orphans |
| `CuaMcpRuntime` | Session-scoped wrapper with dispatcher-compatible `dispatch(action, params)`, bounded concurrency via `max_pending_actions`, config integration (`enabled`, `max_pending_actions`), `validate_required_tools()`, `get_action_tool_map()` |
| `create_and_start_runtime()` | Module-level convenience: create + start in one call |

### 1.2 Modified File: `kryth/bridge/service.py`

| Change | Location |
|--------|----------|
| Import `CuaMcpRuntime`, `McpRuntimeError` | import block (line 61) |
| Add `self._cua_runtime: CuaMcpRuntime | None = None` | `__init__` (line 249) |
| Replace `computer_tool.set_dispatcher(self._dispatch_computer_use_action)` with `CuaMcpRuntime` creation/start + `computer_tool.set_dispatcher(self._cua_runtime.dispatch)` | `_open_agent` (lines 372–393) |
| Add `await self._cua_runtime.stop()` with None-guard and exception handling | `close` (lines 502–507) |

### 1.3 Tool Mapping (KRYTH action → CUA Driver MCP tool)

| KRYTH action | CUA Driver tool | Category |
|--------------|----------------|----------|
| `get_desktop_state` | `get_desktop_state` | Read-only |
| `get_window_state` | `get_window_state` | Read-only |
| `list_apps` | `list_apps` | Read-only |
| `screenshot` | `get_desktop_state` | Read-only (via structuredContent) |
| `verify_state` | `verify_state` | Read-only |
| `click` | `click` | Mutating |
| `move` | `move_cursor` | Mutating |
| `type_text` | `type_text` | Mutating |
| `press_key` | `press_key` | Mutating |
| `scroll` | `scroll` | Mutating |
| `drag` | `drag` | Mutating |
| `hotkey` | `hotkey` | Mutating |
| `invoke_menu` | `invoke_menu` | Mutating |

5 read-only, 8 mutating = 13 actions total. Mapping is identity for all except `screenshot` → `get_desktop_state` and `move` → `move_cursor`.

---

## 2. Evidence Categories

### 2.1 Verified by Execution

| Item | Evidence |
|------|----------|
| Full Python test suite | `1147 passed, 0 failed, 4 skipped` (`python -m pytest -q --tb=short`, 141s, `PYTHONPATH=.`) |
| MCP runtime tests (18/18) | All 18 tests in `tests/test_mcp_runtime.py` pass: binary not found, subprocess start failure, MCP initialize timeout, tools/list timeout, required tool missing, action execution success/failure, action timeout, caller cancellation no state leak, runtime disabled, bounded concurrency, dispatch success, process termination mid-session, malformed response, bridge shutdown pending calls fail, graceful shutdown no orphans, locate binary not installed, action tool map |
| Service import | `from kryth.bridge.service import KrythService` imports without error |
| MCP runtime import | `from tools.computer_use.mcp_runtime import CuaMcpRuntime, McpRuntimeError` imports without error |
| Syntax check | `ast.parse()` on `kryth/bridge/service.py` passes |
| No orphan processes | `McpStdioClient.stop()` force-kills subprocess on graceful shutdown timeout; `close()` calls `runtime.stop()` |

### 2.2 Verified by Unit Test

| Test | Scenario | Result |
|------|----------|--------|
| `test_binary_not_found` | `cua-driver` not on PATH, not installed | PASSED |
| `test_subprocess_start_failure` | Binary exists but fails to start | PASSED |
| `test_mcp_initialize_timeout` | Initialize handshake times out | PASSED |
| `test_tools_list_timeout` | tools/list discovery times out | PASSED |
| `test_required_tool_missing` | Required CUA tool not in discovered tools | PASSED |
| `test_action_execution_success` | Successful `tools/call` returns ok result | PASSED |
| `test_action_execution_failure` | MCP error response from `tools/call` | PASSED |
| `test_action_timeout` | Action exceeds timeout_ms | PASSED |
| `test_caller_cancellation_no_state_leak` | Caller cancels; no pending state leaks | PASSED |
| `test_cua_mcp_runtime_disabled` | `computer_use.enabled = false` | PASSED |
| `test_cua_mcp_runtime_bounded_concurrency` | Reject at `max_pending_actions` capacity | PASSED |
| `test_cua_mcp_runtime_dispatch_success` | `dispatch()` forwards to `call_tool()` | PASSED |
| `test_process_termination_mid_session` | Subprocess dies mid-call | PASSED |
| `test_malformed_response` | Non-JSON or invalid JSON-RPC response | PASSED |
| `test_bridge_shutdown_pending_calls_fail` | Pending calls fail on bridge shutdown | PASSED |
| `test_graceful_shutdown_no_orphans` | Subprocess terminated, no orphans | PASSED |
| `test_locate_cua_driver_binary_not_installed` | `locate_cua_driver_binary()` returns None | PASSED |
| `test_action_tool_map` | 13-action mapping verified | PASSED |

### 2.3 Verified by Source Inspection

| Item | Evidence |
|------|----------|
| Approval backend only | `ComputerUseTool.get_confirmation()` (computer_use_tool.py:194-218) returns `ToolConfirmation` for mutating actions; `safety/approval.py` check at line 435-436 is BEFORE YOLO early-return; `CuaMcpRuntime.dispatch()` never enforces approvals |
| No unrestricted CUA mode | `CuaMcpRuntime` does not set or pass any CUA permission mode; `standard` mode only; `unrestricted` is prohibited per integration plan section 8.1 |
| No CAPTCHA/MFA bypass | No CAPTCHA/MFA handling code in `mcp_runtime.py` or `computer_use_tool.py`; prohibited per integration plan |
| No file uploads | No file dialog, file picker, or upload functionality in `mcp_runtime.py`; file dialog interaction must be composed from existing tools (click, type_text, get_window_state) per integration plan section 3.4 |
| No credential logging | `logger` is used only for lifecycle events (pid, binary, tool count); params are never logged (CREDENTIALS_NEVER_LOGGED) |
| NO_ORPHAN_PROCESSES | `McpStdioClient.stop()` closes stdin, waits for graceful exit, force-kills on timeout; `_on_terminate` callbacks fire; `CuaMcpRuntime.stop()` called from `KrythService.close()` |
| DESKTOP_ONLY_ARCHITECTURE | Python owns MCP subprocess; Rust/Tauri forwards only; no Tauri `computer_action` command added; no `apps/desktop/src-tauri/src/computer_use/mod.rs` created |
| PRESERVE_PYTHON_ENGINE | `agent/agent.py` not modified; tool schemas wired via registry only |
| Bounded concurrency | `CuaMcpRuntime.dispatch()` checks `self._pending_count >= self.max_pending_actions` before each call; counter incremented/decremented around `call_tool()` |
| Timeout propagation | `ComputerUseTool.execute()` passes `timeout_ms` in payload; `CuaMcpRuntime.dispatch()` pops `timeout_ms` and forwards to `call_tool()`; `_send_request` uses `asyncio.wait_for(future, timeout=timeout)` |
| Fail-safe when unavailable | If `start()` returns error (binary not found, disabled, etc.), dispatcher is left unset; `ComputerUseTool.execute()` returns `computer_use_unavailable: True, error_retryable: False` |

### 2.4 Not Tested

| Item | Reason |
|------|--------|
| Real `cua-driver mcp` subprocess | Binary not installed (0.74.10 not on PyPI; SSL broken in environment) |
| Real Windows GUI acceptance (T1–T8) | No interactive Windows desktop available; requires real Windows 11 with cua-driver 0.74.10 |
| End-to-end LLM-driven computer_use action | Requires real CUA Driver binary and interactive desktop |
| Tauri desktop integration (`cargo check`, `npm run type-check`) | Not run in this session; Rust/Tauri side unchanged by Phase 4 |
| `pyproject.toml` dependency resolution | `cua-driver==0.74.10` cannot be installed from PyPI; `pip install kryth` would fail on this dependency |

### 2.5 Blocked by Environment

| Blocker | Detail |
|---------|--------|
| **CUA Driver 0.74.10 not on PyPI** | Latest PyPI release is 0.73.1; 0.74.10 exists only on GitHub main. `pip install cua-driver==0.74.10` fails. `pyproject.toml` line 37 pins 0.74.10 — uninstalable. Per dependency-policy.md rule 7, cannot silently change pin. Packaging blocked until 0.74.10 is published or pin is relaxed to 0.73.1. |
| **SSL broken** | Cannot `pip install` any package from PyPI in this environment. Even `cua-driver==0.73.1` cannot be downloaded locally. |
| **No interactive Windows desktop** | GUI acceptance tests (T1–T8 from integration plan section 9.1) require a real interactive Windows 11 desktop. Cannot be run in headless CI. |
| **Real `cua-driver` binary not available** | Cannot test MCP handshake, tools/list, or tools/call against a real server. All testing uses fake MCP stdio server (in-process StreamReader/StreamWriter pairs). |

---

## 3. Security Properties

| Property | Implementation |
|----------|---------------|
| Approval authority | KRYTH `ApprovalManager.check_approval()` is authoritative (backend-only, `safety/approval.py:435-436` before YOLO early-return). `CuaMcpRuntime.dispatch()` never enforces approvals. |
| CUA permission mode | `standard` only. `unrestricted` mode is prohibited. |
| CAPTCHA/MFA bypass | Prohibited. No bypass code in `mcp_runtime.py` or `computer_use_tool.py`. |
| File uploads | No file dialog/upload functionality. Must be composed from click/type_text/get_window_state if needed. |
| Credential handling | Params never logged. No tokens or PII in event history or checkpoints. |
| Process isolation | `cua-driver mcp` runs as separate child process. Crash isolation: child crash doesn't take down KRYTH. |
| Sandboxability | Separate process can be sandboxed/restricted at OS level. |

---

## 4. Rust/Tauri Integration

Python owns the MCP subprocess; Rust/Tauri forwards only:

- **No Tauri `computer_action` command added** — the WebSocket `computer_action_request`/`computer_action_response` event path is replaced by MCP stdio.
- **No `apps/desktop/src-tauri/src/computer_use/mod.rs` created** — cua-driver is a separate process, not embedded in Tauri.
- **No changes to `tauri.conf.json` resources** — cua-driver binary is not bundled with KRYTH; it must be installed separately (`pip install cua-driver` or added to PATH).
- **No changes to `installer/kryth.iss`** — cua-driver binary not added to Windows installer (blocked by version availability).

If a future phase chooses to bundle the cua-driver binary from the Python wheel (`src/cua_driver/bin/cua-driver.exe`), the following would be needed:
- `tauri.conf.json`: add `binaries/cua-driver-x86_64-pc-windows-msvc.exe`
- `installer/kryth.iss`: add cua-driver binary to file list
- `CUA_DRIVER_BIN` env var or PATH setup to point to bundled binary

---

## 5. Configuration

`ComputerUseConfig` (config/config.py):

| Field | Default | Purpose |
|-------|---------|---------|
| `enabled` | `True` | If `False`, `CuaMcpRuntime.start()` returns `cua_disabled` error; dispatcher not set; tool fails safely |
| `max_pending_actions` | `50` (range 1–1000) | Bounded concurrency; rejection at capacity |

Operators who want to disable `computer_use` entirely can set `computer_use.enabled = false` in their config. No silent change to the default.

---

## 6. Known Issues / Limitations

1. **`cua-driver==0.74.10` not on PyPI** — `pyproject.toml` line 37 pins an uninstalable version. Per dependency-policy.md rule 7, the pin cannot be silently changed. Documented as blocker.
2. **No real `cua-driver` binary available** — All MCP runtime testing uses a fake MCP stdio server (in-process StreamReader/StreamWriter pairs) rather than a real subprocess. This avoids Windows stdio pipe reliability issues but does not validate against the actual CUA Driver.
3. **`Callable` type not imported in mcp_runtime.py** — Line 351 uses `Callable[[], None]` in a type annotation; with `from __future__ import annotations` (line 21), this is a string at runtime and works fine, but static type checkers (mypy, pyright) may flag it. Cosmetic only; no runtime impact.
4. **WebSocket `computer_action_response` handler still registered** — `_handle_computer_action_response` (service.py line 1315-1316) remains registered for incoming WebSocket messages but will never be triggered since `computer_action_request` is no longer emitted. Dead code but harmless.
5. **`McpRuntimeError` imported but unused in service.py** — Imported for potential future error handling; currently unused. Cosmetic only.

---

## 7. Phase 4 Gate Criteria

| Gate | Criterion | Status |
|------|-----------|--------|
| `tools/computer_use/mcp_runtime.py` implemented | McpStdioClient + CuaMcpRuntime with full MCP stdio protocol | ✅ Complete |
| `ComputerUseTool` wired via `set_dispatcher(runtime.dispatch)` | `kryth/bridge/service.py` `_open_agent` creates and starts `CuaMcpRuntime`, sets dispatcher | ✅ Complete |
| Runtime stopped on bridge shutdown | `close()` calls `await self._cua_runtime.stop()` | ✅ Complete |
| 13-action tool mapping | `get_action_tool_map()` returns correct mapping; screenshot → get_desktop_state, move → move_cursor | ✅ Complete (verified by unit test) |
| Security: no unrestricted mode, no CAPTCHA/MFA bypass, no file uploads, no credential logging | Source inspection confirms | ✅ Complete |
| Approval backend only | `ApprovalManager` remains authoritative; dispatcher never enforces approvals | ✅ Complete |
| No orphan processes | Graceful shutdown with force-kill fallback; `on_terminate` callbacks | ✅ Complete (verified by unit test) |
| Bounded concurrency | `max_pending_actions` from config; rejection at capacity | ✅ Complete (verified by unit test) |
| Timeout propagation | `timeout_ms` from params forwarded to MCP call timeout | ✅ Complete (verified by source inspection) |
| Fail-safe when unavailable | Dispatcher left unset if start fails; `computer_use_unavailable` error | ✅ Complete (verified by source inspection) |
| Full test suite no regressions | 1147 passed, 0 failed, 4 skipped | ✅ Complete |
| Real Windows acceptance | Blocked — no interactive desktop | ❌ Blocked by environment |
| Packaging | Blocked — `cua-driver==0.74.10` not on PyPI | ❌ Blocked by environment |

---

## 8. Next Steps (Post-Phase 4)

1. **Resolve CUA Driver version blocker** — Wait for 0.74.10 to be published on PyPI, or relax the pin in `pyproject.toml` to 0.73.1 with explicit user approval (per dependency-policy.md rule 7).
2. **Real Windows GUI acceptance** — Run T1–T8 tests on a real interactive Windows 11 desktop with cua-driver 0.74.10 installed.
3. **Phase 5** — Browser + Computer Use routing: prefer Browser for DOM, Computer Use for native dialogs; Open dialog upload flow.
4. **Phase 6** — Security: approval rules, authorized paths, dedup, redaction.
5. **Phase 7** — Testing: CUA Driver independent + integration tests on Windows.

---

## 9. Files Changed

| File | Action |
|------|--------|
| `tools/computer_use/mcp_runtime.py` | Created (Phase 4 core implementation) |
| `tests/test_mcp_runtime.py` | Created (18 unit tests) |
| `kryth/bridge/service.py` | Modified (import, `_cua_runtime` attribute, `_open_agent` dispatcher wiring, `close()` runtime stop) |
| `docs/COMPUTER_USE_INTEGRATION_PLAN.md` | Modified (Phase 4 status, data flow, files changed, roadmap, risks) |
| `docs/PHASE_4_CUA_MCP_RUNTIME_REPORT.md` | Created (this report) |

No commits, no resets, no stashes, no discards. Working tree changes preserved.
