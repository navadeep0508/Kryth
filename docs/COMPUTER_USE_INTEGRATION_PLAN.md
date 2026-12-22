# KRYTH + CUA Driver Integration Plan

**Status:** Phase 4 complete — Supervised CUA Driver MCP Runtime Integration implemented  
**Branch:** `feature/desktop`  
**Date:** 2026-12-11  
**Author:** Claude Code (agent)  
**Implements:** Architecture decision f50f — CUA Driver as KRYTH's native Computer Use engine

---

## 1. Executive Summary

Do not rebuild computer-use infrastructure from scratch. Reuse the open-source **CUA Driver** (https://github.com/trycua/cua) as KRYTH's native desktop automation engine. KRYTH remains the agent, planner, tool orchestrator, and UI. CUA Driver provides Windows desktop automation (click, type, press_key, scroll, get_desktop_state, get_window_state, list_apps, etc.) through a typed SDK and an MCP stdio interface.

Integration boundary: **CUA Driver as a separate native automation backend**, initially via the **MCP stdio interface** (least invasive, no Rust/Python FFI), with the **Python SDK** (`cua-driver` v0.74.10) as the embedded path for later phases.

**Responsibility separation (mandatory):**
- **Browser tool** — DOM inspection, website navigation, form interaction, website-level verification.
- **CUA Driver** — native Windows UI, desktop screenshots, accessibility information, mouse, keyboard, native dialogs.
- **KRYTH executor** — task lifecycle, permissions, approvals, cancellation, recovery.

**No implementation begins until this corrected plan is saved and reviewed.** Per AGENTS.md rules: do not commit, do not reset/clean/stash/discard existing user changes, do not rewrite the Python agent, do not implement approval enforcement in frontend code, do not introduce parallel agents.

---

## 2. Recommended CUA Driver Version

| Component | Version | Source |
|-----------|---------|--------|
| CUA Driver (Rust workspace) | **0.74.10** | `libs/cua-driver/rust/VERSION`, `rust/Cargo.toml` `[workspace.package]` |
| Python package `cua-driver` | **0.74.10** | `libs/cua-driver/python/pyproject.toml`, `__init__.py` `__version__` |
| C ABI header | **1.1.0** | `libs/cua-driver/rust/include/cua_driver_abi.h` (`CUA_DRIVER_ABI_MAJOR/MINOR/PATCH`) |
| MCP protocol | **2026-07-28** | `libs/cua-driver/docs/mcp-protocol-and-skills.md` |

**Rationale:** Version 0.74.10 is aligned across Rust, Python, and npm distributions (CI validates no version drift). **Before pinning, verify:** exact CUA Driver 0.74.10 release artifacts, Python package (`pip install cua-driver==0.74.10`), Windows compatibility, and MIT license. Preserve required upstream notices. Do not introduce CUA Spaces, CUA Driver Bench, or AGPL perception dependencies.

**Installation (Windows):** `irm https://cua.ai/driver/install.ps1 \| iex` (PowerShell), or bundle the `cua-driver` binary from the Python wheel (`src/cua_driver/bin/`).

---

## 3. Integration Boundary

### 3.1 Architectural Principle

Per AGENTS.md [DESKTOP_ONLY_ARCHITECTURE] and [PRESERVE_PYTHON_ENGINE]:
- **Rust/Tauri shell** owns native process supervision and sidecar lifecycle.
- **Python sidecar** (`kryth/bridge/`) owns the RPC/WebSocket protocol, `KrythService`, tool orchestration, approval authority.
- **CUA Driver** is a **separate native automation backend**, not embedded into the Python agent. It runs as a standalone process (CLI/MCP) or is invoked via its Python SDK wrapper.
- **React frontend** renders data and requests typed operations; it does not execute shell commands or enforce approvals.

### 3.2 Interface Choice: MCP stdio (Phase 1–2) → Python SDK (Phase 3+)

| Interface | Pros | Cons | Phase |
|-----------|------|------|-------|
| **MCP stdio** (`cua-driver mcp`) | No FFI, process isolation, language-agnostic, stdio transport already used by KRYTH bridge | stdio parsing overhead, separate process to supervise | 1–2 (initial) |
| **Python SDK** (`cua_driver.create()`) | In-process, typed structs, lower latency | UniFFI FFI surface, binary must be bundled, version coupling | 3+ (embedded) |
| **MCP envelope carrier** (`CUA_DRIVER_MCP_ENVELOPES=1`) | Namespaced JSON-RPC 2.0 (`cua/driver/v1/*`), structured envelopes | Opt-in, experimental, 32 pending actions limit, 1 MiB input lines | optional |

**Recommended:** Start with MCP stdio. The KRYTH bridge already speaks MCP-like JSON-RPC over WebSocket/stdio. Adding `cua-driver mcp` as a child process and routing `computer_use` tool calls through it is the least invasive path. Evaluate the Python SDK (`cua_driver.create()`) in Phase 3 if latency or process supervision proves problematic. The MCP envelope carrier is an opt-in alternative if structured envelopes are needed later.

### 3.3 Data Flow

```
LLM → Agent → ToolRegistry.invoke("computer_use", {...})
  → KrythService._cua_runtime.dispatch(action, params)
    → CuaMcpRuntime.dispatch() → McpStdioClient.call_tool()
      → MCP tools/call over stdio → cua-driver mcp subprocess
        → cua-driver action (click/type/press_key/scroll/get_desktop_state/...)
        → ToolResult (structuredContent: ActionResult / WindowStateOutput / ...)
      → {"ok": True, "action": ..., "result": ...} or {"ok": False, "error": ..., "code": ...}
    → ToolResult to agent
```

**Architecture (Phase 4 implemented):**
- **Python sidecar** owns the `cua-driver mcp` subprocess lifecycle (start, MCP handshake, tools/list discovery, tools/call routing, graceful shutdown).
- **Rust/Tauri shell** forwards only — it does not handle `computer_use` actions directly. The WebSocket `computer_action_request`/`computer_action_response` event path is replaced by MCP stdio.
- **KRYTH ApprovalManager** remains the authoritative gate for all mutating actions (checked in `ComputerUseTool.get_confirmation()` before `execute()` is called).
- **No file uploads, no CDP, no autonomous GUI interaction, no credential logging.**

**Timeout and cancellation (mandatory):**
- The bridge timeout (default 15s) is **configurable** per action via `timeout_ms` — native dialogs and desktop interactions may require longer.
- Cancellation stops pending CUA actions and invalidates the associated future; stale responses from cancelled actions are discarded and never delivered to a later task.
- Each `tools/call` carries a unique `request_id`; on cancel, the pending future is resolved with a cancellation result and removed from the pending map.
- Bounded concurrency: `max_pending_actions` (default 50, range 1–1000) from `ComputerUseConfig`; rejection at capacity.
- Bridge shutdown: all pending calls are resolved with `cua_bridge_shutdown` error; subprocess is terminated without orphans.

The `computer_use` tool follows the same dispatcher pattern as the existing `browser` tool:
- `InternalBrowserTool` → `ComputerUseTool` (new file)
- `_dispatch_browser_action` → `CuaMcpRuntime.dispatch` (via `ComputerUseTool.set_dispatcher`)
- `browser_action_request` (WebSocket) → `MCP tools/call` (stdio) — replaced in Phase 4

### 3.4 CUA Driver Windows Platform Tools (from audit)

Confirmed Windows tools in `libs/cua-driver/rust/crates/platform-windows/src/tools/`:
- click.rs, double_click.rs, right_click.rs, drag.rs, type_text.rs, press_key.rs, hotkey.rs, scroll.rs, scroll_coordinates.rs, move_cursor.rs
- get_desktop_state.rs, get_window_state.rs, get_accessibility_tree.rs, get_screen_size.rs, get_cursor_position.rs
- list_apps.rs, list_windows.rs, bring_to_front.rs, kill_app.rs, launch_app.rs, set_window_frame.rs, invoke_menu.rs, set_value.rs
- check_permissions.rs, cursor_tools.rs, debug_window_info.rs, zoom.rs

**No dedicated file-dialog tool exists** — file dialog interaction (e.g., native Windows Open dialogs) must be composed from existing tools: `click` (on dialog buttons via UIA), `type_text` (filename input), `get_window_state` (dialog state observation). CUA Driver identifies the Windows Open dialog, its filename field, and file-list controls through UI Automation. **The Open dialog does not contain the website's HTML file input** — that element belongs to the browser page and is activated by the Browser tool before CUA interacts with the native dialog.

### 3.5 CUA Driver UI Automation Stack (Windows)

- **UIA** (`cua-driver-uia/` crate): UI Automation tree enumeration, focus, snapshot, scroll (`src/uia/`)
- **Win32** (`src/win32/`): app/window enumeration, installed apps, edit/combo box access
- **Capture**: DXGI Duplication (screenshots), Windows Graphics Capture (WGC)
- **Input**: keyboard/mouse delivery via input injection (`src/input/`)

---

## 4. Exact Files to Change

### 4.1 New Files

| Path | Purpose |
|------|---------|
| `tools/computer_use/__init__.py` | Package init |
| `tools/computer_use/computer_use_tool.py` | `ComputerUseTool(Tool)` — typed restricted schema |
| `tools/computer_use/mcp_runtime.py` | `CuaMcpRuntime` + `McpStdioClient` — MCP stdio runtime manager for `cua-driver mcp` |
| `tests/test_mcp_runtime.py` | 18 tests covering T1-T15 scenarios with fake MCP stdio server |
| `docs/COMPUTER_USE_INTEGRATION_PLAN.md` | This document |

### 4.2 Modified Files

| Path | Lines | Change |
|------|-------|--------|
| `kryth/bridge/service.py` | import block | Added `from tools.computer_use.mcp_runtime import CuaMcpRuntime, McpRuntimeError` |
| `kryth/bridge/service.py` | `__init__` (~line 249) | Added `self._cua_runtime: CuaMcpRuntime | None = None` |
| `kryth/bridge/service.py` | `_open_agent` (~line 372) | Replaced `computer_tool.set_dispatcher(self._dispatch_computer_use_action)` with `CuaMcpRuntime` creation/start and `computer_tool.set_dispatcher(self._cua_runtime.dispatch)` |
| `kryth/bridge/service.py` | `close` (~line 501) | Added `await self._cua_runtime.stop()` with None-guard and exception handling |
| `pyproject.toml` | dependencies | `cua-driver==0.74.10` pinned (line 37 — uninstalable from PyPI, documented blocker) |
| `pyproject.toml` | dependencies | `mcp>=1.24.0,<2` (line 28) |

### 4.3 Files NOT to Change (preserve per AGENTS.md)

- `agent/agent.py` — do not rewrite the Python agent; only wire tool schemas
- `safety/approval.py` — approval enforcement stays backend-only; no frontend approval logic
- `kryth/bridge/__main__.py`, `kryth/bridge/server.py` — keep sidecar contract and `--describe` working
- `tools/browser/webview_tool.py` — browser tool remains for DOM-based websites; do not merge into computer_use
- `apps/desktop/src-tauri/src/sidecar/mod.rs` — sidecar spawns kryth-bridge; cua-driver is a separate process

---

## 5. Dependencies

### 5.1 Runtime Dependencies

| Dependency | Version | License | Purpose |
|------------|---------|---------|---------|
| `cua-driver` (Python package) | `==0.74.10` | MIT | Python SDK wrapper around cua-driver binary |
| `cua-driver` (binary) | `==0.74.10` | MIT | Native desktop automation executable (bundled in wheel) |
| `cua-driver` (Rust crate) | `==0.74.10` | MIT | Optional: if Rust-level embedding is later chosen |

### 5.2 Dependencies to AVOID

| Dependency | License | Reason |
|------------|---------|--------|
| `cua-perception` | AGPL-3.0-only | Copyleft; KRYTH is MIT/proprietary-friendly. Do not include. |
| Cua Spaces | FSL-1.1-MIT | Not MIT; do not copy. |
| `cua-driver-bench` | FSL-1.1-MIT | Not MIT; do not include. |

### 5.3 Resource Constraints

- **Benchmark CPU and RAM** on the actual KRYTH Windows environment before and after integration.
- **Avoid unnecessary background processes** — no duplicate daemons, no redundant sidecars.
- **Avoid duplicate screenshot capture** — one observation per turn; do not capture both desktop and window state unless required.
- **Keep the integration lightweight** — CUA Driver runs as a child process only when needed; no persistent native automation daemon when idle.

---

## 6. Licensing Considerations

### 6.1 Permitted

- **CUA Driver (`cua-driver`)**: MIT license. Can be bundled, modified, and distributed.
- **CUA Driver Python package**: MIT license. `pip install cua-driver==0.74.10` is fine.
- **CUA Driver C ABI header**: MIT (`SPDX-License-Identifier: MIT` in `cua_driver_abi.h`).

### 6.2 Prohibited

- **`cua-perception`**: AGPL-3.0-only. The OmniParser detector is AGPL. **Do not include, do not import, do not link.** KRYTH must not use `cua_perception` or any AGPL component.
- **Cua Spaces**: FSL-1.1-MIT. Not MIT. Do not copy code from Cua Spaces.
- **CUA Driver Bench**: FSL-1.1-MIT. Do not include.

### 6.3 Required Attribution

- Preserve MIT license notices in bundled `cua-driver` binary and Python package.
- Include `LICENSE` and `THIRD_PARTY_NOTICES.md` from `libs/cua-driver/rust/` in KRYTH distribution.
- Add `cua-driver` to KRYTH's NOTICE/ACKNOWLEDGMENTS file.

---

## 7. Tool Schema: `computer_use`

Following the architecture decision's Phase 3, create **one** `computer_use` tool with a typed restricted schema:

```
computer_use:
  action: Literal[
    "get_desktop_state", "get_window_state", "list_apps",
    "click", "move", "type_text", "press_key", "scroll",
    "screenshot", "drag", "hotkey", "invoke_menu",
    "verify_state"
  ]
  # Action-specific params (typed per action, mirroring CUA Driver contract types)
```

### 7.1 Action Mapping to CUA Driver

| KRYTH action | CUA Driver tool | CUA Driver input type | CUA Driver output |
|--------------|----------------|----------------------|-------------------|
| `get_desktop_state` | `get_desktop_state` | `GetDesktopStateInput` | `GetDesktopStateOutput` |
| `get_window_state` | `get_window_state` | `GetWindowStateInput` | `GetWindowStateOutput` |
| `list_apps` | `list_apps` | `ListAppsInput` | `ListAppsOutput` (`AppInfo[]`) |
| `click` | `click` | `ClickInput` (`ClickButton`, `ClickPosition`) | `ActionResult` |
| `type_text` | `type_text` | `TypeTextInput` | `ActionResult` |
| `press_key` | `press_key` | `PressKeyInput` | `ActionResult` |
| `scroll` | `scroll` | `ScrollInput` (`ScrollDirection`, `ScrollBy`) | `ActionResult` |
| `move` | `move_cursor` | `MoveCursorInput` | `ActionResult` |
| `screenshot` | `get_desktop_state` | `GetDesktopStateInput` | Desktop screenshot + structured state from `structuredContent` |
| `drag` | `drag` | `DragInput` | `ActionResult` |
| `hotkey` | `hotkey` | `HotkeyInput` | `ActionResult` |
| `verify_state` | `verify_state` | `VerifyStateInput` | `VerifyStateOutput` |
| *launch_app* | *launch_app* | *(platform tool)* | *ActionResult* |
| *kill_app* | *kill_app* | *(platform tool)* | *ActionResult* |
| *bring_to_front* | *bring_to_front* | *(platform tool)* | *ActionResult* |
| *set_window_frame* | *set_window_frame* | *(platform tool)* | *ActionResult* |
| *get_accessibility_tree* | *get_accessibility_tree* | *(platform tool)* | *AccessibilityTreeOutput* |

Windows-specific tools (`launch_app`, `kill_app`, `bring_to_front`, `set_window_frame`, `get_accessibility_tree`, `invoke_menu`, `set_value`, `check_permissions`) are available through the same MCP/stdIO interface but are not part of the core `computer_use` schema. Expose them only if a specific Phase 5–6 use case requires them.

### 7.2 ActionResult (all input actions)

```json
{
  "effect": "unverifiable" | "verified",
  "route": "global_input" | "accessibility" | "cdp",
  "delivery": {"mode": "foreground" | "background"},
  "escalation": {"target": "page" | "window", "reason": "effect_unconfirmed" | ...}
}
```

Do not parse coordinates or targets from `content` text; use `structuredContent` only.

---

## 8. Permission and Security Model

### 8.1 CUA Driver Permission Modes

| Mode | CLI flag | Behavior |
|------|----------|----------|
| `standard` (default) | `--permission-mode standard` | Promptless for in-policy work at the CUA layer; KRYTH's backend `ApprovalManager` remains authoritative for all consequential actions regardless of CUA mode |
| `bounded` / `autonomous` | `--permission-mode autonomous --session-policy /trusted/task.yaml` | Session-start approval; unattended inside human-approved capability envelope |
| `unrestricted` | `--permission-mode unrestricted --dangerously-bypass-approvals` | **PROHIBITED** — never used by KRYTH |

**KRYTH backend approval authority (mandatory):** CUA Driver's standard mode is promptless at the CUA layer and does **not** provide KRYTH's approval enforcement. KRYTH's `ApprovalManager.check_approval()` remains the authoritative gate for all mutating computer_use actions (click, type_text, press_key, scroll, drag, hotkey), regardless of the CUA permission mode in effect. CUA mode and KRYTH approval operate at separate layers; KRYTH's decision always wins. Never use `unrestricted` mode.

### 8.2 KRYTH Approval Rules (backend only, per AGENTS.md [APPROVAL_BACKEND_ONLY])

- Read-only actions (`get_desktop_state`, `get_window_state`, `list_apps`): no approval required (`ToolKind.READ` or `SUBAGENT`)
- Mutating actions (`click`, `type_text`, `press_key`, `scroll`, `drag`, `hotkey`): approval required (`risk_level="low"` minimum, `is_dangerous=True` for destructive)
- **File access restricted to authorized paths only** — no unrestricted filesystem access
- Credential paths: always confirm (existing `is_credential_path` in `safety/approval.py`)
- **Never bypass CAPTCHA, MFA, or website security controls** (per architecture decision Phase 6)
- **Prevent duplicate consequential actions** — idempotency keys or dedup on repeated click/type/press_key with same target+params
- **Redact sensitive data from logs and checkpoints** — no passwords, tokens, or PII in event history, checkpoint JSONL, or session store
- All actions observable and auditable (event emission via bridge)

### 8.3 CUA Driver Manifest (bounded mode example)

```yaml
version: 1
mode: autonomous
expires_after: 8h
idle_timeout: 30m
resources:
  applications:
    - bundle_id: "*"  # or specific Windows app IDs
allow:
  tools:
    - get_desktop_state
    - get_window_state
    - list_apps
    - click
    - type_text
    - press_key
    - scroll
deny:
  tools:
    - shell_execute
ask:
  tools:
    - drag
    - hotkey
```

---

## 9. Test Plan

Per architecture decision Phase 7 and AGENTS.md [TESTS_NEVER_REGRESS] (622-passed Python baseline must not regress).

### 9.1 Phase 7a: CUA Driver Independent Tests (Windows)

**All acceptance tests must run on a real interactive Windows 11 desktop.** A successful build, Python import, or MCP connection does **not** count as GUI acceptance evidence.

| Test | Description | Pass criterion |
|------|-------------|----------------|
| T1 | Launch Notepad via CUA Driver | Notepad window appears, `get_window_state` returns window_id and pid |
| T2 | Capture desktop state | `get_desktop_state` returns structuredContent with display info |
| T3 | Type text into Notepad | `type_text` returns ActionResult with effect=verified; text visible in Notepad |
| T4 | Native Open dialog interaction | CUA identifies the Windows Open dialog, its filename field, and file-list controls through UI Automation; the dialog does not contain the website's HTML file input (that belongs to the browser page) |
| T5 | Select authorized file | CUA selects an explicitly authorized file path; file is highlighted/selected in dialog |
| T6 | Verify saved file | File exists on disk with expected content; SHA-256 matches |
| T7 | Approval rejection | Mutating action without approval is rejected; no side effect occurs |
| T8 | Cancellation | In-flight CUA action can be cancelled; runtime state is clean after cancel |

### 9.2 Phase 7b: Integration Test (KRYTH + CUA Driver + Browser)

**File-upload workflow (mandatory):** Uploads normally use a native Windows **Open** dialog — not Ctrl+S Save dialogs.
1. Browser identifies and activates the file input.
2. CUA observes the native Open dialog.
3. CUA selects an explicitly authorized file.
4. Browser re-observes and verifies the selected filename.
5. Browser submits with the required permission.
6. KRYTH verifies successful receipt (SHA-256 match).

**No dedicated file-dialog tool exists** in CUA Driver (confirmed in repository audit). File dialog interaction must be composed from existing tools: `click` (on dialog buttons via UIA), `type_text` (filename input), `get_window_state` (dialog state observation).

| Test | Description | Pass criterion |
|------|-------------|----------------|
| T6 | Open http://127.0.0.1:8765/ in KRYTH browser | Browser navigates successfully, page loads |
| T7 | Identify upload control | Browser `get_elements` or `get_accessibility_tree` finds file input |
| T8 | Activate upload control via Browser | Browser `click` action on file selector succeeds; native Open dialog appears |
| T9 | Select authorized file via CUA Computer Use | CUA `click`/`type_text`/`get_window_state` composition succeeds; file selected in Open dialog |
| T10 | Verify filename via Browser | Browser `read_page` confirms selected filename shown |
| T11 | Submit form via Browser | Browser `click` on submit button succeeds with permission |
| T12 | Verify server receipt | Server received file; SHA-256 of received file matches original |

### 9.3 Regression Tests (must not regress)

| Suite | Command | Baseline |
|-------|---------|----------|
| Python tests | `rtk python -m pytest -q --tb=short` | 622 passed (per docs/DEVELOPMENT_STATUS.md) |
| TypeScript | `rtk npx tsc --noEmit` (tui/) | Clean |
| TUI tests | `rtk bun test` (tui/) | Pass |
| Desktop type check | `rtk npm run type-check` (apps/desktop/) | Clean |
| Desktop tests | `rtk npm test` (apps/desktop/) | Pass |
| Rust check | `cargo check` (apps/desktop/src-tauri/) | Clean |

### 9.4 Mock vs Real Execution Distinction

Per architecture decision working rules: clearly distinguish mocks from real execution.
- **Mock tests**: Use `unittest.mock` to patch `cua_driver` calls; verify KRYTH tool schema and dispatch logic without a real desktop.
- **Real tests**: Run on Windows 11 with actual `cua-driver` binary; verify desktop automation actually works.
- All test files must be marked `# REAL_EXECUTION` or `# MOCKED` at the top.

---

## 10. Phase-by-Phase Implementation Roadmap

| Phase | Goal | Key Deliverable | Gate |
|-------|------|-----------------|------|
| 1 | Repository audit | Architecture audit + integration plan | Corrected plan saved and user-approved |
| 2 | Integration design | MCP stdio boundary design | tsc/cargo check clean |
| 3 | `computer_use` tool | `tools/computer_use/computer_use_tool.py`; register in registry | Python tests pass |
| **4** | **Supervised CUA Driver MCP Runtime Integration** | **`tools/computer_use/mcp_runtime.py`; `CuaMcpRuntime` wired to `ComputerUseTool` via `set_dispatcher`; 18 tests; full suite green** | **1147 passed, 0 failed, 4 skipped** |
| 5 | Browser + Computer Use routing | Prefer Browser for DOM, Computer Use for native dialogs; Open dialog upload flow | Integration test T6–T12 pass |
| 6 | Security | Approval rules, authorized paths, no CAPTCHA/MFA bypass, dedup, redaction | Security review passes |
| 7 | Testing | CUA Driver independent + integration tests on Windows | All Phase 7 tests pass on real interactive desktop |

**No implementation before Phase 1 approval.** Implement in small phases. Run real Windows desktop tests. Do not commit. Do not introduce parallel agents.

### 9.5 Acceptance Test Commands

All acceptance tests run on a real interactive Windows 11 desktop. No build/import/MCP connection counts as GUI acceptance evidence.

```powershell
# Python regression baseline (must not regress)
rtk python -m pytest -q --tb=short

# Desktop type check and tests
rtc npm run type-check   # working directory: apps/desktop/
rtc npm test             # working directory: apps/desktop/

# Rust check
cargo check              # working directory: apps/desktop/src-tauri/

# CUA Driver GUI acceptance (manual, real Windows desktop)
# T1-T8: Notepad launch, desktop state, text input, Open dialog, file selection, SHA-256 verify, approval rejection, cancellation
# T6-T12: Browser upload integration (Open dialog flow)
```

### 9.6 Remaining Risks

| Risk | Impact | Mitigation |
|------|--------|------------|
| MCP contract discovery | Tool schemas must be validated against live MCP tools/list response, not assumed from `_native_contract` | At Phase 2 startup, call `tools/list` via MCP stdio, validate required action schemas (click, type_text, press_key, scroll, get_desktop_state, get_window_state, list_apps), fail safely if any required tool or field is missing |
| Python SDK is a binary wrapper | Bundled `cua-driver.exe` must ship with KRYTH | Verify wheel includes `bin/cua-driver.exe` on Windows |
| Windows UIA dependencies | Requires interactive desktop session | Tests must run on real Windows console/RDP, not headless CI |
| Screenshot behavior | `get_desktop_state` provides desktop screenshot + structured state; `computer_use.screenshot` does **not** map to `zoom` unless verified against the actual API | Use `get_desktop_state` for desktop capture; verify `zoom` mapping against actual CUA Driver 0.74.10 API before claiming it |
| Headless WebView2 limitation | Desktop app GUI tests need interactive session | Schedule GUI acceptance on physical Windows 11 machine |
| Duplicate consequential actions | Repeated click/type/press_key could cause double-submit | Idempotency keys or dedup on same target+params |
| **CUA Driver version blocker** | `cua-driver==0.74.10` is **not available on PyPI** (latest 0.73.1; 0.74.10 exists only on GitHub main). `pip install cua-driver==0.74.10` fails. `pyproject.toml` pins 0.74.10 which is uninstalable. | Per dependency-policy.md rule 7, cannot silently change pin. Documented as blocker. Packaging blocked until 0.74.10 is published or pin is relaxed to 0.73.1. |
| **Real Windows acceptance BLOCKED** | No interactive desktop available in this environment. GUI acceptance tests (T1–T8) cannot run. | Documented as blocker. Acceptance requires a real interactive Windows 11 desktop with cua-driver 0.74.10 installed. |

---

## 12. Conclusion

CUA Driver v0.74.10 (MIT) is the recommended native computer-use engine for KRYTH. Integration via MCP stdio initially, with Python SDK as a later option. The integration boundary preserves KRYTH's architecture: Rust owns native boundaries, Python owns intelligence and approval authority, React renders data.

**Phase 2 approved.** Integration design skeleton may proceed with these limits:
- Implement the typed ComputerUseTool schema and registration.
- Establish the MCP stdio process lifecycle and protocol boundary.
- Define request/response correlation, timeout and cancellation handling.
- Add backend permission checks and audit-event contracts.
- Add Rust dispatch scaffolding.
- Add unit tests and mock MCP contract tests.

Do not yet:
- Enable unrestricted desktop automation.
- Implement autonomous file uploads.
- Modify the existing Browser automation implementation.
- Claim real Windows GUI acceptance.
- Package or distribute the CUA binary before release and licensing verification.
- Commit, reset, clean, stash or discard existing changes.

Before requesting approval for Phase 3, provide:
1. Exact changed-file list.
2. Actual MCP tool names and schemas discovered from CUA.
3. Permission enforcement and cancellation test results.
4. Python, TypeScript and Rust regression results.
5. Confirmation that existing KRYTH browser functionality remains unchanged.
6. Remaining blockers for real Windows GUI testing.