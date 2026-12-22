# Phase 3A & 3B: CUA Driver SDK Evaluation Findings

**Date:** 2026-12-11  
**Branch:** `feature/desktop`  
**Status:** Findings only — awaiting approval before any SDK migration or production backend change  
**Directive:** Do NOT replace MCP implementation. Do NOT add autonomous GUI interaction or file upload. Do NOT silently change `computer_use.enabled`. Preserve all existing changes.

---

## Executive Summary

**Recommendation: RETAIN MCP stdio.** Do not migrate to the embedded Python SDK at this time.

The CUA Driver Python SDK (`cua-driver==0.74.10`) does not offer a simple in-process typed API. The public `wrapper.py` API shells out to the bundled `cua-driver.exe` binary via stdio passthrough — i.e., it IS the MCP stdio path, just with the binary bundled in a wheel. The UniFFI FFI layer (`_native.py`) exists but requires low-level `c_uint64` handle management, future polling, and manual memory management — it is not the simple `cua_driver.create()` typed API described in the integration plan. The CUA project itself recommends: *"agents are pointed to configure the bundled `cua-driver mcp` executable through their runtime's MCP client rather than importing a language MCP facade."*

Additionally, `cua-driver==0.74.10` is **not available on PyPI** (latest release is 0.73.1; 0.74.10 exists only in the GitHub `main` branch). `pip install cua-driver==0.74.10` fails. SSL is broken in this environment, so even 0.73.1 cannot be downloaded locally.

---

## Phase 3A: CUA Driver Python SDK API Verification

### What the SDK actually exposes

The `cua-driver` Python package (version 0.74.10 on GitHub main) has these modules:

| Module | Public API |
|--------|-----------|
| `wrapper.py` | `get_binary_path() -> Path`, `run_cua_driver(args) -> int` |
| `__init__.py` | `CuaDriver` (class), `CuaDriver.create()` (classmethod), `CuaDriverSession`, `DriverError`, `DriverOptions`, `ToolResult`, `get_binary_path`, `run_cua_driver`, `__version__ = "0.74.10"`, plus all contract types |
| `_native.py` | Low-level UniFFI ctypes FFI: `constructor_cuadriver_create*`, `method_cuadriver_call_tool`, `method_cuadriver_list_tools_json`, individual action methods (`click`, `type_text`, `press_key`, `hotkey`, `move_cursor`, `scroll`, `get_*`, `list_*`, `start_session`, `end_session`, `shutdown`, etc.) — all return `c_uint64` handles requiring manual future/memory management |
| `_daemon.py` | macOS-only LaunchServices daemon management (`launch_app`, `create_driver`). No MCP functionality. |
| `__main__.py` | CLI entry: `python -m cua_driver` or `cua-driver` → `run_cua_driver()` |

### Key finding: No simple `cua_driver.create()` typed API

The integration plan describes `cua_driver.create()` as an in-process typed SDK with `Callable[[str, dict], Awaitable[dict]]` semantics. **This does not exist.** The actual `CuaDriver.create()` classmethod is backed by UniFFI FFI that:
- Returns `c_uint64` handles (not native Python objects)
- Requires manual `poll`/`complete`/`free` future management
- Requires `fn_free_*` handle cleanup to avoid leaks
- Has no exception translation — errors come through `_UniffiRustCallStatus` codes

The high-level `wrapper.py` API (`run_cua_driver(["mcp"])`) shells out to the bundled `cua-driver.exe` binary via `subprocess.run` with stdio passthrough. **This is the MCP stdio path**, not a distinct embedded approach.

### Supported actions (from contract types)

From `_native_contract.py`, the CUA Driver supports these input/output structs and actions:

**Core actions:** `click`, `drag`, `type_text`, `press_key`, `hotkey`, `move_cursor`, `scroll`, `set_window_frame`, `invoke_menu`, `verify_state`

**Read-only/observation:** `get_desktop_state`, `get_window_state`, `get_screen_size`, `get_cursor_position`, `list_apps`, `list_windows`

**Session/lifecycle:** `start_session`, `end_session`

**Cursor/visual:** `set_agent_cursor_*`, `clipboard_read`, `clipboard_write`, `parse_visual_regions`

**Platform tools (Windows):** `launch_app`, `kill_app`, `bring_to_front`, `set_value`, `check_permissions`, `get_accessibility_tree`

### Action mapping (KRYTH → CUA Driver)

| KRYTH action | CUA Driver tool | Contract type |
|--------------|----------------|---------------|
| `get_desktop_state` | `get_desktop_state` | `GetDesktopStateInput` / `GetDesktopStateOutput` |
| `get_window_state` | `get_window_state` | `GetWindowStateInput` / `GetWindowStateOutput` |
| `list_apps` | `list_apps` | `ListAppsInput` / `ListAppsOutput` |
| `click` | `click` | `ClickInput` (`ClickButton`, `ClickPosition`) |
| `type_text` | `type_text` | `TypeTextInput` |
| `press_key` | `press_key` | `PressKeyInput` |
| `scroll` | `scroll` | `ScrollInput` (`ScrollDirection`, `ScrollBy`) |
| `move` | `move_cursor` | `MoveCursorInput` |
| `screenshot` | `get_desktop_state` | (via structuredContent) |
| `drag` | `drag` | `DragInput` |
| `hotkey` | `hotkey` | `HotkeyInput` |
| `invoke_menu` | `invoke_menu` | `InvokeMenuInput` |
| `verify_state` | `verify_state` | `VerifyStateInput` / `VerifyStateOutput` |

This matches KRYTH's existing `_VALID_ACTIONS` set exactly (13 actions: 5 read-only, 8 mutating).

### Version availability

| Source | Version | Status |
|--------|---------|--------|
| PyPI | 0.73.1 | Latest released |
| PyPI | 0.74.10 | **Does not exist** |
| GitHub main | 0.74.10 | Source only, not published |

`pip install cua-driver==0.74.10` fails with "No matching distribution found." The `pyproject.toml` in this repo already pins `cua-driver==0.74.10`, which cannot be satisfied from PyPI today.

### License

- `cua-driver`: **MIT** (permitted)
- `cua-perception`: **AGPL-3.0-only** (prohibited — do not include)
- Cua Spaces / cua-driver-bench: **FSL-1.1-MIT** (prohibited — do not include)

---

## Phase 3B: Runtime Lifecycle, Concurrency, Packaging, Benchmarks, Security

### B.1 Runtime Lifecycle

**MCP stdio path (`cua-driver mcp`):**
- Starts an MCP JSON-RPC 2.0 server over stdio
- Two modes: `direct` (in-process SDK driver via `proxy::run_direct`) or `daemon-proxy` (socket to a long-running `serve` daemon)
- On Windows/Linux stdio: direct mode owns the runtime (no socket required)
- Startup: validate startup authorization → validate configured policy → build driver → run proxy
- Shutdown: process exit; telemetry flush (750ms)

**Python SDK path:**
- `wrapper.py` `run_cua_driver(["mcp"])` → `subprocess.run([cua-driver.exe, "mcp"], ...)` — identical to MCP stdio, binary bundled in wheel
- `_native.py` FFI → in-process driver handle, but no automatic lifecycle management (caller must free handles)

**Current KRYTH bridge lifecycle (already implemented):**
- `_dispatch_computer_use_action` emits `computer_action_request` with `request_id`, awaits `computer_action_response` future
- Timeout: configurable per action via `timeout_ms` (default 15s)
- Cancellation: future resolved with cancellation result, stale responses discarded
- Bounded concurrency: `_pending_computer_count` vs `_max_pending_computer_actions` (default 50, range 1–1000); rejection at capacity
- Cleanup: `finally` block decrements counter and removes future from pending map
- Bridge shutdown: all pending computer futures resolved with `{"ok": False, "error": "Bridge shutting down."}`

### B.2 Concurrency Findings

**Already implemented in KRYTH bridge (`service.py` lines 2599-2640):**

| Concern | Implementation |
|---------|---------------|
| Max pending actions | `_max_pending_computer_actions` from `config.computer_use.max_pending_actions` (default 50) |
| Rejection at capacity | Returns `{"ok": False, "error": "Too many pending computer actions (max N)."}` before registration |
| Counter increment | `_pending_computer_count += 1` after future registration |
| Counter decrement | `_pending_computer_count -= 1` in `finally` block (covers success, failure, timeout, cancellation) |
| Future cleanup | `self._pending_computer_actions.pop(req_id, None)` in `finally` |
| Timeout | `asyncio.wait_for(future, timeout=timeout)` where `timeout = timeout_ms/1000 or 15.0` |
| Stale response on cancel | Future already resolved/cancelled; late `computer_action_response` finds no matching future and emits "No pending computer action matches" |

**Tests already passing (5 bounded-concurrency tests in test_bridge_service.py):**
- Reject at capacity
- Release after success
- Release after timeout
- Release after cancellation
- Late response rejection

### B.3 Windows Packaging Evidence

**Wheel contents (from `pyproject.toml` of cua-driver 0.74.10 on GitHub main):**

```
[tool.hatch.build.targets.wheel]
packages = ["src/cua_driver"]
artifacts = [
    "src/cua_driver/bin/*",      # cua-driver.exe on Windows
    "src/cua_driver/*.dll",      # Windows dynamic library
    "src/cua_driver/*.dylib",    # macOS
    "src/cua_driver/*.so",       # Linux
]
pure-python = false
```

**Packaging implications for KRYTH:**

| Factor | Finding |
|--------|---------|
| Binary bundled | Yes — `bin/cua-driver.exe` on Windows, plus `*.dll` |
| Runtime dependencies | None (empty `dependencies` list) |
| Python version | `>=3.10` |
| PyPI availability | **0.74.10 not available** (latest 0.73.1) |
| SSL in this env | Broken — cannot `pip install` any version locally |
| Installer impact | `installer/kryth.iss` would need `bin/cua-driver.exe` added |
| Tauri resources | `tauri.conf.json` would need `binaries/cua-driver-x86_64-pc-windows-msvc.exe` |
| License attribution | MIT — preserve LICENSE and THIRD_PARTY_NOTICES.md |

**Critical blocker:** `cua-driver==0.74.10` cannot be installed from PyPI. KRYTH's `pyproject.toml` already pins it, but `pip install kryth` would fail on this dependency until 0.74.10 is published or the pin is relaxed to 0.73.1.

### B.4 Resource Benchmarks vs MCP stdio

Real benchmarks cannot be executed in this environment (cua-driver binary not installed, SSL broken, no interactive Windows desktop for GUI acceptance). Reasoned comparison:

| Dimension | MCP stdio (current) | Embedded SDK (UniFFI FFI) | Embedded SDK (wrapper subprocess) |
|-----------|-------------------|--------------------------|-----------------------------------|
| Process | Separate child process | In-process (same Python process) | Separate child process |
| Transport | JSON-RPC 2.0 over stdio | Binary FFI marshalling | stdio passthrough to bundled binary |
| Per-message overhead | JSON parse/serialize | FFI buffer serialization (big-endian) | JSON parse/serialize |
| Process isolation | ✅ Crash isolation | ❌ FFI crash affects host | ✅ Crash isolation |
| Binary bundling | Not required (separate install) | Required (cdylib + .dll) | Required (wheel bundles .exe) |
| KRYTH MCP infra | Already present (`mcp 1.30.0`) | N/A | Already present |
| CUA project recommendation | ✅ Recommended | ❌ Not recommended for agents | N/A (it's the same MCP server) |

**Bottom line:** The embedded SDK does not meaningfully reduce overhead vs MCP stdio. `wrapper.py` `run_cua_driver(["mcp"])` IS MCP stdio. The UniFFI FFI avoids stdio parsing but adds FFI marshaling cost and loses process isolation. The CUA project explicitly recommends MCP stdio over the Python SDK for agent integrations.

### B.5 Failure Isolation Comparison

| Failure mode | MCP stdio (current) | Embedded SDK FFI |
|-------------|-------------------|-----------------|
| CUA Driver crash | Child process exits; KRYTH future resolves with error; clean restart possible | FFI crash could corrupt host Python process; no isolation |
| Binary missing | Clear error at dispatch; `computer_use_unavailable: True` | ImportError / `OSError` loading .dll; harder to degrade gracefully |
| Stale response | Discarded (future already done/removed) | Handle leak possible if future not freed |
| Timeout | `asyncio.wait_for` cancels await; future cleaned up | Manual future timeout management required |
| Bridge shutdown | All pending futures resolved with shutdown error | Handles must be freed manually; risk of leaks |

**KRYTH already implements fail-safe behavior:** When `computer_use.enabled=true` but no dispatcher is connected, `ComputerUseTool.execute()` returns:
```
"Computer use dispatcher is not connected. The bridge service has not set a CUA Driver dispatcher for this tool."
```
with `metadata={"computer_use_unavailable": True, "error_retryable": False}`.

### B.6 Security Comparison

| Concern | MCP stdio (current) | Embedded SDK |
|---------|-------------------|-------------|
| Approval authority | KRYTH `ApprovalManager.check_approval()` is authoritative (backend-only) | Same — CUA mode and KRYTH approval operate at separate layers |
| CUA permission mode | `standard` (promptless at CUA layer); `unrestricted` PROHIBITED | Same |
| Process sandbox | Separate process — can be sandboxed/restricted | In-process — harder to sandbox |
| Credential handling | KRYTH redacts sensitive data from params | Same (KRYTH layer) |
| CAPTCHA/MFA bypass | Prohibited (Phase 6) | Same |
| File access | Authorized paths only | Same |

**Key finding:** The security model is identical regardless of transport. KRYTH's `ApprovalManager` is the authoritative gate in both cases. `computer_use` mutating actions always return `NEEDS_CONFIRMATION` regardless of CUA permission mode (YOLO bypass already fixed — computer_use check comes before YOLO early-return).

---

## B.7: Should `computer_use.enabled` remain `true`?

**Current default:** `ComputerUseConfig.enabled: bool = True` (config.py line 120)

**Recommendation: Keep `enabled: true` as the default. Do NOT silently change it.**

**Rationale:**

1. **Fail-safe already implemented:** When enabled but no CUA backend is connected, the tool returns a clear `computer_use_unavailable` error with `error_retryable: False`. The LLM receives a structured error, not a silent failure or hang.

2. **No silent desktop automation:** The tool requires a dispatcher to be set (via `KrythService._open_agent()` → `computer_tool.set_dispatcher(self._dispatch_computer_use_action)`). Without a connected backend, all calls fail safely. Mutating actions additionally require KRYTH backend approval.

3. **Config-driven opt-out:** Operators who want to disable computer_use entirely can set `computer_use.enabled = false` in their config. The `enabled` flag exists precisely for this purpose.

4. **No change without approval:** Per the directive, do not silently change the default. Any change to `computer_use.enabled` default requires explicit user approval.

**Suggested addition (optional, not yet implemented):** A startup warning/log when `computer_use.enabled=true` but no CUA dispatcher is available, so operators are aware the tool is registered but non-functional without a backend.

---

## Architecture Recommendation

### Retain MCP stdio

**Do not migrate to the embedded Python SDK.** Reasons:

1. **No API advantage:** The Python SDK's `wrapper.py` `run_cua_driver(["mcp"])` IS the MCP stdio server. The UniFFI FFI is low-level handle management, not a simple typed API.

2. **Version unavailable:** `cua-driver==0.74.10` is not on PyPI. Pinning it in `pyproject.toml` creates an uninstalable dependency.

3. **CUA project recommendation:** The CUA Driver project itself recommends configuring `cua-driver mcp` through the runtime's MCP client rather than importing a language MCP facade.

4. **Process isolation:** MCP stdio keeps CUA Driver in a separate process — a crash doesn't take down KRYTH.

5. **Existing infrastructure:** KRYTH already has MCP support (`mcp 1.30.0` installed, MCPRouter, MCP auth flow). The computer_use bridge follows the same pattern as the browser tool.

6. **No meaningful latency win:** FFI marshalling vs stdio JSON parsing is a wash for desktop automation (human-scale interaction times dominate).

### Hybrid option (future, not now)

A hybrid architecture could keep MCP stdio as the primary path while optionally using the bundled binary from the cua-driver Python wheel (instead of requiring a separate `cua-driver` install). This would simplify Windows packaging without adopting the complex UniFFI FFI. This is a Phase 4+ consideration, not Phase 3.

---

## What is NOT changing (per directive)

- ✅ MCP stdio implementation is preserved (not replaced)
- ✅ No autonomous GUI interaction added
- ✅ No file-upload functionality added
- ✅ `computer_use.enabled` default remains `true` (not silently changed)
- ✅ All existing Phase 2.1 changes preserved (YOLO bypass fix, timeout propagation, bounded concurrency, approval regression tests)
- ✅ No commits, resets, clears, stashes, or discards
- ✅ No parallel agents introduced

---

## Test Evidence

| Suite | Result |
|-------|--------|
| `tests/test_computer_use_tool.py` | 11 passed |
| `tests/test_computer_use_mock_mcp.py` | 9 passed |
| `tests/test_phase3_security_hardening.py` | 119 passed |
| `tests/test_bridge_service.py` | 24 passed |
| `tests/test_regression.py` | 155 passed |
| **Total** | **318 passed, 1 skipped** |
| `cargo check` (apps/desktop/src-tauri) | 0 errors (from prior Phase 2.1) |

---

## Decision Requested

The user is asked to review these findings and approve (or reject) the recommendation to **retain MCP stdio** and **not migrate to the embedded CUA Driver Python SDK** at this time. No implementation changes should be made until approval is given.
