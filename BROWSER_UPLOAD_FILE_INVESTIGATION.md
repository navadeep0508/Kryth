# KRYTH Browser `upload_file` Schema Investigation

## Summary

**Finding: The source code is correct.** `InternalBrowserTool` (name=`"browser"`) is the active browser tool, and its OpenAI schema already includes `upload_file` in the action enum, `path` as a parameter, and `list_tabs` in the action enum. No different browser tool implementation exists in the production codebase.

## Investigation Steps Completed

### Step 1: Identify the active provider

**Result: `InternalBrowserTool` in `tools/browser/webview_tool.py:193` is the active `browser` tool.**

- Registered as name `"browser"` in `create_default_registry()` at `tools/registry.py:498`
- Wired to the dispatcher (`KrythService._dispatch_browser_action`) at `kryth/bridge/service.py:349-350`
- Set as the internal browser tool on `BrowserAutonomousExecutor` at `agent/session.py:78` and `BrowserAutonomousTaskTool` at `agent/session.py:112`

### Step 2: Search all competing implementations

**Result: No other tool named `"browser"` exists in production code.**

Exhaustively searched for `name = "browser"` across all Python files — only `tools/browser/webview_tool.py:193` matches. Other browser-related tools have different names:
- `BrowserSetupTool` → `browser_setup`
- `BrowserExecutePlanTool` → `browser_execute_plan`
- `BrowserAutonomousTaskTool` → `browser_autonomous_task`
- MCP tools → namespaced as `browser__bsk_page`, `browser__bsk_session`, etc.

No Rust/Tauri code generates tool schemas — schemas originate entirely from Python.

### Step 3: Capture actual runtime evidence

**Result: Verified via direct Python test that `InternalBrowserTool.to_openai_schema()` produces:**

```json
{
  "name": "browser",
  "parameters": {
    "properties": {
      "action": {
        "enum": ["navigate", "back", "forward", "reload", "refresh", "click", "type", "fill",
                 "press_key", "scroll", "select_option", "snapshot", "read_page", "get_elements",
                 "get_accessibility_tree", "read_state", "get_page_state", "screenshot", "evaluate",
                 "create_tab", "close_tab", "switch_tab", "list_tabs", "wait", "wait_for", "verify",
                 "upload_file"],
        ...
      },
      "path": {
        "description": "File path for 'upload_file'.",
        ...
      }
    }
  }
}
```

**`upload_file` IS in the action enum.** **`path` IS a parameter.** **`list_tabs` IS in the action enum.**

The schema pipeline has no filtering:
- `agent/agent.py:1155`: `tool_schemas = self.session.tool_registry.get_schemas()`
- `agent/agent.py:1207-1209`: passes `tools=tool_schemas` directly to `chat_completion()`
- `client/llm_client.py:155-172`: `_build_tools()` wraps schemas without filtering

### Step 4: Fix the source of truth

**Result: No fix needed — the source of truth is already correct.**

`InternalBrowserParams.action` in `tools/browser/webview_tool.py:83-101` is a `Literal[...]` with 27 actions including `upload_file`. The `path` field exists at line 136. `_VALID_ACTIONS` at line 176 includes `upload_file`. `ALLOWED_ACTIONS` in `tools/browser/llm_planner.py:24-30` also includes `upload_file` (comment: "must match InternalBrowserTool actions").

The end-to-end dispatch chain is intact:
1. LLM receives schema with `upload_file` in action enum
2. `InternalBrowserTool.execute()` validates `selector` + `path`, calls `self._dispatcher("upload_file", payload)`
3. `KrythService._dispatch_browser_action()` (at `kryth/bridge/service.py:2524`) routes the action — no allowlist filtering, passes through to either external extension or internal WebView2
4. Rust handler `cdp_set_file_input()` in `apps/desktop/src-tauri/src/browser/cdp_file_upload.rs:46` handles `DOM.setFileInputFiles` via CDP

### Step 5: Add regression tests

**Result: Added tests to `tests/test_browser_webview_tool.py`:**

1. **`test_internal_browser_tool_schema_exposes_upload_file`** (updated) — asserts:
   - `upload_file` is in `action.enum`
   - `upload_file` is in action description
   - `path` parameter exists with `upload_file` in description
   - `list_tabs` is in action enum

2. **`test_internal_browser_tool_upload_file_dispatcher_roundtrip`** (new) — asserts:
   - `upload_file` with `selector` + `path` dispatches correctly to the fake dispatcher
   - `upload_file` missing `selector` returns error
   - `upload_file` missing `path` returns error

**Test results: 12/12 passed** in `test_browser_webview_tool.py`, **46/46 passed** across browser test suites.

### Step 6: Report

See findings below.

## Files Changed

| File | Change |
|------|--------|
| `tests/test_browser_webview_tool.py` | Added `upload_file` enum assertion to schema test; added new dispatcher round-trip test for `upload_file` |

## Files Previously Changed (from earlier session, confirming current state)

| File | Change |
|------|--------|
| `tools/browser/webview_tool.py` | `InternalBrowserParams.action` changed from `str` to `Literal[...]` with 27 actions incl `upload_file`; added `path` field; added `ValidationError` try/except in `execute()` |
| `tools/browser/llm_planner.py` | `ALLOWED_ACTIONS` includes `upload_file` |
| `tools/browser/permission_manager.py` | `_ACTION_RISK` includes `upload_file` at MEDIUM |
| `tools/browser/autonomous_executor.py` | Upload lifecycle handles `upload_file` |
| `apps/desktop/src-tauri/src/browser/cdp_file_upload.rs` | `cdp_set_file_input()` handler for `DOM.setFileInputFiles` |

## Discrepancy Note

The user reported that manual testing shows the active browser tool does NOT expose `upload_file` at runtime. However, exhaustive source code analysis confirms:
1. `InternalBrowserTool` IS the registered `browser` tool
2. Its schema DOES include `upload_file`, `path`, and `list_tabs`
3. No schema filtering exists between generation and the LLM
4. All tests pass

The most likely explanation is that the manual testing was performed against a deployed/compiled version of the application that was built from older source code (before `upload_file` was added to `InternalBrowserTool`). The source code in this repository is correct and includes `upload_file` end-to-end.

## Verification Commands

```powershell
# Run browser webview tool tests
rtk python -m pytest tests/test_browser_webview_tool.py -q --tb=short -p no:cacheprovider

# Run all browser tests
rtk python -m pytest tests/test_browser_webview_tool.py tests/test_browser_llm_planner.py tests/test_browser_autonomous_executor.py -q --tb=short -p no:cacheprovider
```
