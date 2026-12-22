# KRYTH Agent Tools Reliability Audit

## Registered Non-Browser Tool Inventory

Inspected via `create_default_registry(Config())` with `config.browser.enabled = False`:

| Tool | Kind | Module |
|---|---|---|
| `read`, `write`, `edit`, `multi_write`, `apply_patch` | `read` / `write` | `tools.core.{read,write,edit,multi_write,apply_patch}` |
| `ask_user` | `read` | `tools.core.ask_user` |
| `bash` | `bash` | `tools.core.bash` |
| `list_directories`, `grep`, `glob` | `read` | `tools.core.{directories,grep,glob}` |
| `search`, `fetch` | `network` | `tools.network.{search,fetch}` |
| `plan`, `memory`, `update_artifact`, `request_plan_review` | `memory` | `tools.core.{plan,artifacts}`, `tools.memory.memory` |
| `terminal_start`, `terminal_status`, `terminal_logs`, `terminal_input`, `terminal_stop`, `terminal_restart`, `terminal_list` | `bash` | `tools.core.terminal` |
| `test_runner` | `bash` | `tools.core.test_runner` |
| `skill_search`, `skill_plan`, `skill_load` | `read` | `tools.skills.skill_tools` |
| `mcp_search`, `mcp_activate` | `read` / `mcp` | `tools.mcp.lazy_tools` |
| `subagent_codebase_investigator`, `subagent_code_reviewer`, `subagent_software_architect`, `subagent_test_writer`, `subagent_debugger`, `parallel_subagents` | `subagent` | `tools.subagents.subagents` |

Browser tools (`browser_setup`, `browser_execute_plan`, `browser`, `browser_autonomous_task`) are explicitly excluded from this audit and were not executed or modified.

## Root Causes Found & Fixed

1. **`tools/core/error_recovery.py`**: `_categorize()` used literal substring matching (`pattern.lower() in lowered`) on regex patterns such as `r"package.*not.*found"` and checked `_NETWORK_PATTERNS` (which contained `timeout`) before `_TIMEOUT_PATTERNS`. Fixed to use `re.search(..., re.IGNORECASE)`, prioritize timeout over network, and add `RESOURCE_NOT_FOUND`, `STALE_RESOURCE`, `DUPLICATE_INVOCATION`, `UNSUPPORTED_OPERATION`, and `EXPECTED_REJECTION`.
2. **`tools/core/shells.py` & `tools/core/bash.py`**: `detect_command_shell_conflict()` did not flag unquoted `&&` or `||` on Windows PowerShell 5.x, and `BashTool.execute()` did not invoke `detect_command_shell_conflict()`. Fixed to detect unquoted `&&`/`||` for PowerShell < 7 (leaving quoted strings and PowerShell 7+ untouched) and fail fast with `SHELL_MISMATCH`.
3. **`tools/registry.py`**: `ToolRegistry.invoke()` lacked duplicate failed-call prevention and standardized execution metadata. Added per-registry fingerprinting (`operation_fingerprint` + resolved `cwd`), `RETRY_BLOCKED` short-circuiting with the exact original error preserved, `clear_failure_history()`, and `execution_id`/`started_at`/`completed_at`/`duration_ms`/`working_directory`/`attempt_count` metadata.
4. **`tools/memory/memory.py`**: `delete`, `list`, and `clear` did not lowercase `params.action`, writes were non-atomic without explicit UTF-8 encoding, and `set`/`delete` had no read-after-write/delete verification. Fixed with normalized action/key handling, atomic UTF-8 temp-file writes, and verified postconditions.
5. **`tools/subagents/subagents.py`**: `SubAgentTool` lacked observable worker lifecycle states and cooperative cancellation checks, and `ParallelSubagentTool` returned `success_result` even when all tasks failed. Added `WorkerLifecycleState` transitions, `invocation.is_cancelled()` checks, `duration_ms` metadata, and `error_result` when zero parallel tasks succeed.

## Already-Sound Components Confirmed

- **`tools/core/test_runner.py` & `tools/core/dependency_validator.py`**: Already resolve monorepo workspace manifests (`apps/desktop/package.json` for Vitest, nearest `pyproject.toml`/`pytest.ini` for pytest, nearest `Cargo.toml` for cargo) without requiring root Vitest.
- **`tools/mcp/manager.py` & `tools/mcp/lazy_tools.py`**: Already distinguish live-only built-in `browser` clients (`configured=False`, `activatable=False`, `builtin=True`) from configured external MCP servers.
