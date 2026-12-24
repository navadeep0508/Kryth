# KRYTH Phase 6 — Browser Wrapper Certification (`browser_setup`, `browser_autonomous_task`, `browser_execute_plan`)

**Date:** 2026-12-24  
**Scope:** Individual and workflow certification of the three high-level browser wrapper tools in `tools/browser/`.  
**Test Suite:** `tests/tool_certification/test_browser_wrappers.py` (`4 passed in 5.80s`).

---

## 1. Environment & Honest Verification Boundaries

- **Internal WebView2 `browser` tool:** Available and verified live inside `kryth-desktop.exe` (tested in Phase 7 CUA suite).
- **External `bsk` CLI / Browser Extension MCP (`browser__bsk_*`):** `bsk` is not installed on the test host (`Get-Command bsk` empty). Therefore, `BrowserSetupTool`, `BrowserExecutePlanTool`, and `bsk` MCP dispatch paths were certified against a protocol-accurate async MCP client stub returning `classify_mcp_outcome`-compatible payloads (`{output, is_error, structured}`), while `BrowserAutonomousTaskTool` was certified with a real `BrowserAutonomousExecutor`, real `ApprovalManager`, and fake internal dispatcher + planner.

---

## 2. Wrapper-by-Wrapper Audit

### 2.1 `browser_setup` (`tools/browser/setup_tool.py`)
- **Schema (`BrowserSetupParams`):** `require_extension: bool = False`.
- **Dependencies:** `BrowserManager` (`ensure_ready`, `mcp_manager.get_client("browser")`, `check_version()`, `registered_tools`).
- **Verified Behaviors:**
  - Missing `BrowserManager` returns structured `ToolResult.error_result("BrowserManager is not initialized for this session.")`.
  - Fast-path reuse when `state == BrowserState.READY` and `mcp_client.status.value == "connected"` with `reused_connection: True`.
  - Fresh `ensure_ready(require_extension=False)` transitions state to `READY` and surfaces `registered_tools` and `version`.
  - Error propagation when `ensure_ready()` fails (`ready=False`, `error_retryable=False`).

### 2.2 `browser_autonomous_task` (`tools/browser/autonomous_task_tool.py`)
- **Schema (`BrowserAutonomousTaskInput`):** `goal: str`, `max_actions: int` (validated `>= 1`), `backend` (`auto` / `internal`).
- **Dependencies:** `BrowserManager`, connected `browser` MCP client (or `ensure_ready`), live internal `browser` tool (`_internal_browser_tool` or `browser_manager.tool_registry.get("browser")`), `BrowserAutonomousExecutor`, `ApprovalManager`, `LLMClient` / planner factory.
- **Verified Behaviors:**
  - Invalid params (`max_actions: 0`) fail fast with `"Invalid parameters"`.
  - Missing `BrowserManager` fails closed (`"not initialized"`).
  - Missing internal browser tool fails closed (`"No browser tool with a live dispatcher is available for this session."`).
  - Workflow B (`navigate` -> completion) succeeds end-to-end through `BrowserAutonomousExecutor` with action count and `goal_achieved` tracking.
  - Mid-run `asyncio.CancelledError` propagates cleanly and leaves the internal browser dispatcher usable for subsequent calls.

### 2.3 `browser_execute_plan` (`tools/browser/plan_tool.py`)
- **Schema (`BrowserExecutePlanParams`):** `goal: str`, `steps: list[...]`, `initial_context_id: str | None`, `stop_when_goal_achieved: bool`.
- **Dependencies:** `BrowserManager`, connected `browser` MCP client, `BrowserOrchestrator`, `ApprovalManager` (`compute_plan_hash` confirmation binding).
- **Verified Behaviors:**
  - Missing `BrowserManager` fails closed.
  - Workflow C (multi-step `bsk_session(open)` -> `bsk_inspect(read_state)` on `tab-A`) executes both steps in order and preserves `tab_id` targeting.
  - Workflow D (two-tab isolation: `tab-A` vs `tab-B`) passes independent `tab_id` arguments without cross-tab leakage.
  - Step timeout (`cfg.browser.connection_timeout = 0.2s` vs `2.0s` MCP call) fails cleanly with structured `replan_required=True` / error result.
  - Workflow E (mid-step cancellation via `task.cancel()`) propagates `asyncio.CancelledError` and leaves `BrowserExecutePlanTool` reusable on subsequent plans.

---

## 3. Command & Output

```powershell
.venv\Scripts\python.exe -m pytest -v tests/tool_certification/test_browser_wrappers.py
```

Result:
- `test_browser_setup_valid_fastpath_missing_manager_and_error` — **PASSED**
- `test_browser_autonomous_task_lifecycle_errors_cancel_and_workflows` — **PASSED**
- `test_browser_execute_plan_workflows_tabs_timeout_and_errors` — **PASSED**
- `test_workflow_e_cancellation_keeps_browser_usable` — **PASSED**
- Summary: **4 passed in 5.80s** (0 failed, 0 skipped).
