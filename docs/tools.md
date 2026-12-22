# KRYTH Tools Reference

| Category | Tools |
|---|---|
| **Filesystem** | `read`, `write`, `edit`, `multi_write`, `apply_patch`, `glob`, `grep`, `list_directories` |
| **Terminal & Tests** | `bash`, `terminal_start`, `terminal_status`, `terminal_logs`, `terminal_input`, `terminal_stop`, `terminal_restart`, `terminal_list`, `test_runner` |
| **Planning & Memory** | `plan`, `memory`, `update_artifact`, `request_plan_review` |
| **Research** | `search`, `fetch` |
| **Skills & MCP** | `skill_search`, `skill_plan`, `skill_load`, `mcp_search`, `mcp_activate` |
| **Subagents** | `subagent_codebase_investigator`, `subagent_code_reviewer`, `subagent_software_architect`, `subagent_test_writer`, `subagent_debugger`, `parallel_subagents` |

## Reliability Features
- **PowerShell 5.1 conflict detection:** Unquoted `&&` / `||` is flagged with `SHELL_MISMATCH` before execution.
- **Monorepo `test_runner`:** Resolves `apps/desktop/package.json` → `vitest`, `pyproject.toml`/`pytest.ini` → `pytest`, and `Cargo.toml` → `cargo`.
- **Duplicate-call prevention:** Repeated identical failures return `RETRY_BLOCKED` with the original error preserved.
- **Self-test:** `python -m tools.core.agent_self_test` (non-browser, isolated inside `.kryth/agent-test-temp/` with guaranteed cleanup).
