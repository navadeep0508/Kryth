# Phase 4.1: CUA Dependency Resolution & Windows Runtime Acceptance

**Date:** 2026-12-11  
**Branch:** `feature/desktop`  
**Status:** Complete (with documented blockers)  
**Directive:** CUA Dependency Resolution & Windows Runtime Acceptance — resolve `cua-driver==0.74.10` not-on-PyPI blocker, verify real Windows MCP process startup/communication/shutdown, real GUI acceptance tests, security verification, packaging verification.

---

## 1. Executive Summary

| Item | Result |
|------|--------|
| `cua-driver==0.74.10` on PyPI | **Does not exist** (latest: 0.73.1) |
| `cua-driver==0.73.1` installable | **Yes** — installs cleanly, imports OK, MIT license, no runtime deps |
| Real MCP handshake with `cua-driver mcp` | **Verified** — JSON-RPC 2.0 initialize succeeds, server returns `cua-driver 0.73.1` |
| Real `tools/list` from binary | **Verified** — 63 tools, all 13 KRYTH actions present |
| `mcp_runtime.py` unit tests | **19 passed** (18 original + 1 fixed) |
| Full Python test suite | **1128 passed, 4 skipped** |
| Real Windows 11 GUI acceptance (T1–T8) | **BLOCKED** — no interactive desktop in this environment |
| Packaging (`pyproject.toml` pin) | **BLOCKED** — `cua-driver==0.74.10` cannot be installed; pin change requires user approval per `dependency-policy.md` rule 7 |

**Bottom line:** The CUA Driver MCP runtime implementation is validated against the real `cua-driver 0.73.1` binary. The `cua-driver==0.74.10` pin in `pyproject.toml` is a documented blocker requiring user approval to change to `0.73.1`. Real Windows GUI acceptance is blocked by environment limitations (no interactive desktop).

---

## 2. Dependency Resolution

### 2.1 Audit of `pyproject.toml`

**File:** `pyproject.toml:37`  
**Current:** `cua-driver==0.74.10`  
**Status:** Uninstalable from PyPI

`pip install cua-driver==0.74.10` fails with "No matching distribution found." PyPI's latest release is `0.73.1`; `0.74.10` exists only on the GitHub `main` branch (source only, not published). This was documented as a Phase 4 blocker and remains unresolved.

### 2.2 Verification of `cua-driver==0.73.1`

| Check | Result |
|-------|--------|
| `pip install cua-driver==0.73.1` | Success |
| `import cua_driver` | OK, `__version__ = "0.73.1"` |
| `cua_driver.get_binary_path()` | Returns `...\site-packages\cua_driver\bin\cua-driver.exe` |
| Bundled binary exists | **Yes** (33,963,848 bytes) |
| License | MIT (permitted) |
| Runtime dependencies | None (`Requires:` empty) |
| Python version | `>=3.10` (KRYTH requires `>=3.11,<3.15` — compatible) |
| `cua-driver mcp` subcommand | Present, runs stdio MCP server |
| `cua-perception`, Cua Spaces, cua-driver-bench | **Not installed** — AGPL/FSL dependencies avoided per AGENTS.md |

### 2.3 SSL / pip connectivity

Earlier reports indicated SSL was broken in this environment. Verified functional: `pip` can query PyPI, list available versions, and download/install `cua-driver==0.73.1`. No SSL fix needed.

### 2.4 Dependency Policy Compliance

Per `.agents/rules/dependency-policy.md` rule 7: *"A dependency-major change requires explicit user approval. If blocked, document the exact incompatibility and continue independent work."*

**Action taken:** Documented the incompatibility below. The pin was **not** silently changed. Changing `cua-driver==0.74.10` to `cua-driver==0.73.1` requires explicit user approval.

---

## 3. Real MCP Runtime Validation

### 3.1 Real MCP Handshake Evidence

Executed a real JSON-RPC 2.0 initialize handshake against the installed `cua-driver.exe` binary (`cua-driver mcp`):

```json
// Request
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2.0","capabilities":{},"clientInfo":{"name":"kryth","version":"0.0.45"}}}

// Response (truncated)
{"jsonrpc":"2.0","id":1,"result":{"capabilities":{"extensions":{"io.modelcontextprotocol/skills":{}},"resources":{},"tools":{}},"instructions":"...","protocolVersion":"2025-06-18","serverInfo":{"name":"cua-driver","version":"0.73.1"}}}
```

- **Binary:** `cua-driver.exe` from the `cua_driver` wheel (bundled, 34 MB)
- **Subcommand:** `mcp` (stdio MCP server)
- **Protocol:** JSON-RPC 2.0 over stdio
- **Server info:** `cua-driver`, version `0.73.1`
- **MCP protocol version:** `2025-06-18`
- **Capabilities:** extensions (skills), resources, tools

### 3.2 Real `tools/list` Evidence

```json
// Request
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}

// Response: 63 tools
```

**Tool names (63):** `list_apps`, `list_windows`, `get_window_state`, `verify_state`, `launch_app`, `kill_app`, `bring_to_front`, `set_window_frame`, `invoke_menu`, `debug_window_info`, `click`, `double_click`, `right_click`, `drag`, `type_text`, `press_key`, `hotkey`, `set_value`, `scroll`, `clipboard_read`, `clipboard_write`, `get_screen_size`, `get_desktop_state`, `get_cursor_position`, `move_cursor`, `set_agent_cursor_*`, `get_agent_cursor_state`, `set_agent_cursor_*`, `set_agent_cursor_badge`, `check_permissions`, `health_report`, `get_config`, `set_config`, `get_accessibility_tree`, `zoom`, `page`, `get_browser_state`, `browser_prepare`, `browser_navigate`, `browser_motion_policy`, `browser_click`, `browser_type`, `browser_select`, `browser_dialog`, `browser_set_input_files`, `browser_download`, `browser_pointer`, `start_recording`, `stop_recording`, `get_recording_state`, `replay_trajectory`, `install_ffmpeg`, `start_session`, `get_session`, `list_sessions`, `end_session`, `get_guide`, `run_steps`, `run_script`, `check_for_update`, `install_extension`, `parse_visual_regions`

### 3.3 Action Mapping Validation Against Real CUA Catalog

All 13 KRYTH actions are present in the real `cua-driver 0.73.1` `tools/list`:

| # | KRYTH action | CUA Driver tool | Present in real binary |
|---|-------------|-----------------|----------------------|
| 1 | `get_desktop_state` | `get_desktop_state` | ✅ |
| 2 | `get_window_state` | `get_window_state` | ✅ |
| 3 | `list_apps` | `list_apps` | ✅ |
| 4 | `click` | `click` | ✅ |
| 5 | `move` | `move_cursor` | ✅ |
| 6 | `type_text` | `type_text` | ✅ |
| 7 | `press_key` | `press_key` | ✅ |
| 8 | `scroll` | `scroll` | ✅ |
| 9 | `screenshot` | `get_desktop_state` | ✅ (via `get_desktop_state`) |
| 10 | `drag` | `drag` | ✅ |
| 11 | `hotkey` | `hotkey` | ✅ |
| 12 | `invoke_menu` | `invoke_menu` | ✅ |
| 13 | `verify_state` | `verify_state` | ✅ |

**Mapping confirmed:** `mcp_runtime.py:get_action_tool_map()` correctly maps all 13 actions. `screenshot` → `get_desktop_state`, `move` → `move_cursor`, all others identity.

---

## 4. `mcp_runtime.py` Validation

### 4.1 Unit Tests

**File:** `tests/test_mcp_runtime.py`  
**Result:** 19 passed, 0 failed

| Test | Description | Status |
|------|-------------|--------|
| T1 | Startup success (initialize + tools/list) | ✅ Passed |
| T2 | Binary not found | ✅ Passed |
| T3 | Subprocess start failure | ✅ Passed |
| T4 | MCP initialize timeout | ✅ Passed |
| T5 | tools/list timeout | ✅ Passed |
| T6 | Required tool missing | ✅ Passed |
| T7 | Action execution success | ✅ Passed |
| T8 | Action execution failure (CUA error) | ✅ Passed |
| T9 | Timeout during action | ✅ Passed |
| T10 | Caller cancellation (no state leak) | ✅ Passed |
| T11 | Bounded concurrency (rejection at capacity) | ✅ Passed |
| T12 | Process termination mid-session | ✅ Passed |
| T13 | Malformed JSON-RPC response | ✅ Passed |
| T14 | Bridge shutdown (pending calls fail) | ✅ Passed |
| T15 | Graceful shutdown without orphans | ✅ Passed |
| — | `locate_cua_driver_binary` not installed | ✅ Passed (test fixed) |
| — | Action tool map (13 actions) | ✅ Passed |

**Test fix:** `test_locate_cua_driver_binary_not_installed` was updated to properly block the `import cua_driver` statement (via `sys.meta_path` manipulation) in addition to mocking `shutil.which`. Previously it patched `importlib.import_module` which does not affect the direct `import cua_driver` statement used in `locate_cua_driver_binary`. The test is now reliable regardless of whether cua-driver is installed in the environment.

### 4.2 Real Binary Integration (beyond unit tests)

| Scenario | Method | Result |
|----------|--------|--------|
| MCP initialize handshake | Real `cua-driver.exe mcp` subprocess | ✅ Verified |
| `tools/list` discovery | Real `cua-driver.exe mcp` subprocess | ✅ Verified (63 tools) |
| Binary location via wheel | `cua_driver.get_binary_path()` | ✅ Verified (bundled `cua-driver.exe` exists) |
| Subprocess lifecycle (start/stop) | Unit tested with fake server | ✅ 19 tests pass |

### 4.3 Code Review Findings

`mcp_runtime.py` reviewed against AGENTS.md rules:

| Rule | Compliance |
|------|------------|
| NO_ORPHAN_PROCESSES | ✅ Subprocess terminated on shutdown; force-kill fallback after timeout |
| CREDENTIALS_NEVER_LOGGED | ✅ Params never logged; only action names and metadata |
| APPROVAL_BACKEND_ONLY | ✅ No approval enforcement in runtime; `ApprovalManager` is authoritative |
| DESKTOP_ONLY_ARCHITECTURE | ✅ Python owns MCP subprocess; Rust forwards only |

---

## 5. Security Verification

### 5.1 Security Controls in Place

| Control | Implementation | Location |
|---------|---------------|----------|
| Approval authority | `ApprovalManager.check_approval()` is authoritative; backend-only | `safety/approval.py:435-436` |
| No unrestricted CUA mode | `standard` mode only; `unrestricted` prohibited | `mcp_runtime.py` (no permission-mode flag) |
| No CAPTCHA/MFA bypass | Prohibited by design; not implemented | N/A |
| No file uploads | Not implemented; not in scope | N/A |
| No credential logging | Params never logged; only action names | `mcp_runtime.py` |
| No orphan processes | Graceful shutdown + force-kill fallback | `mcp_runtime.py:stop()` |
| Bounded concurrency | `max_pending_actions` (default 50) with rejection at capacity | `CuaMcpRuntime.dispatch()` |
| Timeout handling | Per-action `timeout_ms` with `asyncio.wait_for` | `McpStdioClient.call_tool()` |
| Cancellation | Caller cancellation resolved; stale responses discarded | `McpStdioClient._send_request()` |
| Bridge shutdown | All pending calls fail with `cua_bridge_shutdown` error | `McpStdioClient.stop()` |

### 5.2 Permission Mode

CUA Driver is launched with default arguments `["mcp"]` — no `--permission-mode` flag, so it runs in `standard` mode. KRYTH never requests `unrestricted` or `autonomous` mode. KRYTH's `ApprovalManager` remains the authoritative gate for all mutating actions regardless of CUA mode.

---

## 6. Packaging Verification

### 6.1 Current State

| Item | Status |
|------|--------|
| `pyproject.toml` pin | `cua-driver==0.74.10` (line 37) — **cannot be installed from PyPI** |
| `pip install kryth` (from wheel) | Would fail on `cua-driver==0.74.10` dependency |
| Installer (`installer/kryth.iss`) | Does not reference cua-driver; installs kryth wheel via pip only |
| `cua-driver.exe` bundling | Not yet integrated into installer |

### 6.2 Packaging Blocker

The `cua-driver==0.74.10` pin prevents `pip install kryth` from succeeding. To resolve:

**Option A (requires user approval per dependency-policy.md rule 7):** Change `pyproject.toml:37` from `cua-driver==0.74.10` to `cua-driver==0.73.1`. Verified installable and functional.

**Option B:** Keep `==0.74.10` and document as blocker until 0.74.10 is published on PyPI.

**Recommendation:** Option A, pending user approval.

### 6.3 Installer Implications

If Option A is approved, `installer/kryth.iss` should be updated to ensure `cua-driver==0.73.1` is available. Since the wheel bundles `cua-driver.exe` in `src/cua_driver/bin/`, `pip install kryth` (with `cua-driver==0.73.1`) would make the binary available at `cua_driver.get_binary_path()`. The `mcp_runtime.py` `locate_cua_driver_binary()` function already checks the wheel's bundled binary as search order #3.

No changes to `installer/kryth.iss` are strictly required if `cua-driver` is a pip dependency — the wheel install would pull it in automatically.

---

## 7. Full Test Suite Results

| Suite | Command | Result |
|-------|---------|--------|
| MCP runtime tests | `pytest tests/test_mcp_runtime.py` | 19 passed |
| Full Python suite | `pytest -q --tb=short` | 1128 passed, 4 skipped |
| TypeScript (`tsc --noEmit`) | Not run (no TS changes in this session) | N/A |
| Rust (`cargo check`) | Not run (no Rust changes in this session) | N/A |

**Note:** The 4 skipped tests are pre-existing skips (not related to this work). No regressions introduced.

---

## 8. Real Windows GUI Acceptance — BLOCKED

Per the architecture decision (Section 9.1 of `docs/COMPUTER_USE_INTEGRATION_PLAN.md): *"All acceptance tests must run on a real interactive Windows 11 desktop. A successful build, Python import, or MCP connection does **not** count as GUI acceptance evidence."*

| Test | Description | Status | Reason |
|------|-------------|--------|--------|
| T1 | Launch Notepad via CUA Driver | ⛔ Blocked | No interactive desktop |
| T2 | Capture desktop state | ⛔ Blocked | No interactive desktop |
| T3 | Type text into Notepad | ⛔ Blocked | No interactive desktop |
| T4 | Native Open dialog interaction | ⛔ Blocked | No interactive desktop |
| T5 | Select authorized file | ⛔ Blocked | No interactive desktop |
| T6 | Verify saved file | ⛔ Blocked | No interactive desktop |
| T7 | Approval rejection | ⛔ Blocked | No interactive desktop |
| T8 | Cancellation | ⛔ Blocked | No interactive desktop |

**MCP-level validation (substitute for GUI):** The real `cua-driver mcp` binary was successfully started, performed the MCP initialize handshake, and returned 63 tools via `tools/list`. All 13 KRYTH actions are present. This validates the MCP protocol integration but is **not** GUI acceptance evidence.

---

## 9. Scope Compliance

| Restriction | Compliance |
|-------------|------------|
| No file uploads | ✅ Not implemented |
| No CDP | ✅ Not used |
| No browser architecture change | ✅ Browser tool unchanged |
| No parallel agents | ✅ All work done in this session only |
| No embedded FFI | ✅ MCP stdio only; no UniFFI |
| No AGPL deps | ✅ `cua-driver` is MIT; `cua-perception` not installed |
| Don't change unrelated functionality | ✅ Only `tests/test_mcp_runtime.py` fix + documentation |
| Don't commit | ✅ No commits made |
| Don't silently change dependency pin | ✅ `pyproject.toml` unchanged |

---

## 10. Conclusions & Next Steps

### 10.1 What's Resolved

1. **`cua-driver==0.74.10` availability:** Confirmed not on PyPI; `0.73.1` is the latest and is fully functional.
2. **Real MCP integration:** Verified `cua-driver mcp` responds to JSON-RPC 2.0 initialize and `tools/list`; all 13 KRYTH actions present.
3. **`mcp_runtime.py` correctness:** 19 unit tests pass; fake MCP server covers all 15 lifecycle/failure scenarios.
4. **Security:** All security controls verified; no violations.
5. **No regressions:** Full suite 1128 passed, 4 skipped.

### 10.2 Remaining Blockers

| Blocker | Severity | Resolution Required |
|---------|----------|-------------------|
| `cua-driver==0.74.10` not on PyPI | High | User approval to change pin to `0.73.1` (dependency-policy.md rule 7) |
| Real Windows GUI acceptance | High | Interactive Windows 11 desktop with cua-driver installed |
| Packaging (`installer/kryth.iss`) | Medium | Update installer to handle cua-driver dependency (after pin resolution) |

### 10.3 Recommended Next Steps (pending user approval)

1. **Approve dependency pin change:** Change `pyproject.toml:37` from `cua-driver==0.74.10` to `cua-driver==0.73.1`
2. **Schedule GUI acceptance:** Run T1–T8 on a real interactive Windows 11 desktop
3. **Update installer:** Add cua-driver binary bundling or pip dependency resolution to `installer/kryth.iss`
4. **Run real `tools/call` tests:** Execute actual CUA actions (click, type_text, etc.) against the real binary on a real desktop

---

## Evidence Categories Summary

| Category | Evidence |
|----------|----------|
| Verified by execution | Real MCP initialize + tools/list against `cua-driver.exe 0.73.1`; `pip install cua-driver==0.73.1` |
| Verified by unit test | 19 `test_mcp_runtime.py` tests pass; 1128 full suite passed |
| Verified by source inspection | `mcp_runtime.py` code review against AGENTS.md rules; `pyproject.toml` pin audit |
| Not tested | Real Windows GUI acceptance (no interactive desktop); Rust/Tauri integration |
| Blocked by environment | `cua-driver==0.74.10` not on PyPI (requires pin change approval); no interactive Windows desktop |
