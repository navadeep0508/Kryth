# KCI Tool Reliability Certification Report

**Date:** 2026-12-24  
**Baseline Commit:** `66cb2a8` (`main`, `release: KRYTH v0.1.0 desktop hardening, startup optimization, and public release docs`)  
**Scope:** Complete inventory, isolated & edge-case testing, cross-tool workflows, concurrency, and live `cua-driver` desktop validation of all **39 registered tools** in `tools.registry.create_default_registry`.

---

## 1. Certification Decision

**CONDITIONALLY CERTIFIED — documented non-critical gaps**

- All core file, shell, persistent terminal, testing, memory, planning, artifact, skill, network, subagent, and `browser` WebView2 tools passed isolated, edge-case, concurrency, and end-to-end workflow verification.
- Non-critical gaps preventing unconditional `CERTIFIED`:
  1. `mcp_activate` is **NOT APPLICABLE** because no external MCP servers are configured in this workspace.
  2. High-level browser wrapper tools (`browser_setup`, `browser_autonomous_task`, `browser_execute_plan`) were **NOT TESTED** individually in this run (the underlying `browser` tool and its actions were verified end-to-end via `cua-driver`).
  3. The `browser` tool requires an active KRYTH Desktop WebView2 host (`SKIPPED` in offline pytest; **PASS** in live `cua-driver` desktop execution).

---

## 2. Complete Tool Inventory (39 Registered Tools)

| Tool | Kind | Status | Evidence / Notes |
|---|---|---|---|
| `write` | `write` | **PASS** | `tests/tool_certification/test_file_and_shell_tools.py` — Unicode, nested dirs, empty file, >120 KB file, `overwrite=True`; **EXPECTED NEGATIVE** on `overwrite=False` & `../outside_cert.txt` |
| `read` | `read` | **PASS** | Unicode readback, empty file, `offset`/`limit` pagination; **EXPECTED NEGATIVE** on missing path |
| `edit` | `write` | **PASS** | Exact replacement verified; **EXPECTED NEGATIVE** on non-matching `old_string` |
| `apply_patch` | `write` | **PASS** | KRYTH `*** Begin Patch` / `<<<<<<< SEARCH` format verified; **EXPECTED NEGATIVE** on missing context |
| `multi_write` | `write` | **PASS** | Multi-file creation verified; **EXPECTED NEGATIVE** on partial outside-workspace failure |
| `list_directories` | `read` | **PASS** | Workspace listing verified; **EXPECTED NEGATIVE** on nonexistent directory |
| `grep` | `read` | **PASS** | Pattern match & zero-match empty result verified |
| `glob` | `read` | **PASS** | Recursive `**/*.py` match & zero-match empty result verified |
| `bash` | `bash` | **PASS** | PowerShell command execution, non-zero exit code, and 1s timeout enforcement verified |
| `terminal_start` | `bash` | **PASS** | Interactive Python sessions `cert_repl_1` & `cert_repl_2` started concurrently |
| `terminal_status` | `bash` | **PASS** | Live status polling verified; **EXPECTED NEGATIVE** on `nonexistent_term_xyz` |
| `terminal_logs` | `bash` | **PASS** | Buffered stdout retrieval (`ECHO:hello_kryth`, `ECHO2:second_session`) verified |
| `terminal_list` | `bash` | **PASS** | Listed concurrent active sessions |
| `terminal_input` | `bash` | **PASS** | Interactive stdin delivery to live sessions verified; **EXPECTED NEGATIVE** on stopped/dead session |
| `terminal_restart` | `bash` | **PASS** | Clean session restart verified |
| `terminal_stop` | `bash` | **PASS** | Clean termination and zero orphan processes verified |
| `test_runner` | `bash` | **PASS** | `pytest` pass/fail/skip/invalid-path + `vitest` in `apps/desktop` verified |
| `browser` | `network` | **PASS** | Live KRYTH Desktop + `cua-driver`: `navigate`, `snapshot`, `get_elements`, `click_ref`, `screenshot`, `get_accessibility_tree`, `probe_dom`; **EXPECTED NEGATIVE** `ELEMENT_NOT_FOUND` on `#missing_selector_cert_999` |
| `browser_setup` | `mcp` | **NOT TESTED** | Registered in default registry; omitted from isolated invocation |
| `browser_autonomous_task` | `mcp` | **NOT TESTED** | Registered wrapper over `browser`; not invoked in isolation |
| `browser_execute_plan` | `mcp` | **NOT TESTED** | Registered wrapper over `browser`; not invoked in isolation |
| `skill_search` | `read` | **PASS** | Verified against isolated disposable skill |
| `skill_load` | `read` | **PASS** | Loaded disposable skill; **EXPECTED NEGATIVE** on `nonexistent_skill_cert_999` |
| `skill_plan` | `read` | **PASS** | Task-to-skill planning verified |
| `mcp_search` | `read` | **PASS** | Empty-state behavior verified cleanly |
| `mcp_activate` | `mcp` | **NOT APPLICABLE** | No MCP servers configured; invalid server rejected (**EXPECTED NEGATIVE**) |
| `subagent_codebase_investigator` | `subagent` | **PASS** | Bounded inspection of `buggy.py` completed against live model |
| `subagent_code_reviewer` | `subagent` | **PASS** | Reviewed investigator output for zero-division risk against live model |
| `subagent_software_architect` | `subagent` | **PASS** | Bounded interface proposal completed against live model |
| `subagent_debugger` | `subagent` | **PASS** | Bounded `ZeroDivisionError` diagnosis completed against live model |
| `subagent_test_writer` | `subagent` | **PASS** | Bounded edge-case test listing completed against live model |
| `parallel_subagents` | `subagent` | **PASS** | Concurrent `inv-1` & `rev-1` tasks completed cleanly |
| `ask_user` | `read` | **PASS** | Verified with bound requester; **EXPECTED NEGATIVE** unbound + `RETRY_BLOCKED` guard |
| `memory` | `memory` | **PASS** | Isolated `set`, `get`, `list`, `delete`, key isolation, missing-key **EXPECTED NEGATIVE** |
| `update_artifact` | `memory` | **PASS** | Persisted `.kryth/artifacts/default/task.md` with parsed checklist metadata |
| `plan` | `memory` | **PASS** | `add`, `list`, `complete` with verification evidence; **EXPECTED NEGATIVE** on invalid ID |
| `request_plan_review` | `memory` | **PASS** | Executed cleanly without crash |
| `search` | `network` | **PASS** | Valid query schema & structured response verified |
| `fetch` | `network` | **PASS** | Local controlled HTTP server fetch verified; **EXPECTED NEGATIVE** on invalid URL & 1s timeout |

---

## 3. Cross-Tool Integration & Concurrency Results

| Workflow | Tools Exercised | Result |
|---|---|---|
| **Workflow A — File & Shell** | `write`, `read`, `glob`, `grep`, `bash` (`pytest`) | **PASS** |
| **Workflow B — Browser (`cua-driver`)** | `browser` (`navigate`, `snapshot`, `get_elements`, `click_ref`, `screenshot`, `get_accessibility_tree`, `probe_dom`, negative `click`) | **PASS** |
| **Workflow C — Testing** | `write`, `test_runner` (`pytest` + `vitest`) | **PASS** |
| **Workflow D — Sub-agent** | `subagent_codebase_investigator` → `subagent_code_reviewer` | **PASS** |
| **Workflow E — Planning & Artifacts** | `plan`, `update_artifact`, `request_plan_review`, `ask_user` | **PASS** |
| **Workflow F — Terminal Lifecycle** | `terminal_start`, `terminal_list`, `terminal_status`, `terminal_input`, `terminal_logs`, `terminal_restart`, `terminal_stop` | **PASS** |
| **Concurrency** | `asyncio.gather(read, read, glob, grep)`, concurrent `cert_repl_1` + `cert_repl_2`, `parallel_subagents` | **PASS** |

---

## 4. Defects Discovered & Fixed During Session

1. **Workspace folder climb on explicit folder pick:** `kryth/bridge/service.py` (`_handle_set_cwd`) and `apps/desktop/src-tauri/src/lib.rs` (`start_bridge_inner`) climbed upward to parent `.kryth`/`.git` directories, overriding `projects/openSkydive` with `projects`. Fixed and verified via `tests/test_set_cwd_workspace.py`, `cargo test --lib` (`103 passed`), and live `cua-driver` folder selection.
2. **Collapsed-viewport `horizontal-overflow` false positive:** `agent/harness/verification.py` and `agent/harness/visual_quality.py` flagged `scrollWidth=152 > innerWidth=2` when the preview pane was collapsed. Added `inner_width >= 200` guard and verified via `tests/test_dom_audit_viewport.py`.

---

## 5. Test Execution Summary & Cleanup

- `pytest -q tests/tool_certification/` — **12 passed, 1 skipped** (`test_browser_actions_workflow_b_and_cleanup` skipped in offline pytest; verified live via `cua-driver`).
- `cua-driver` live desktop validation against `kryth-desktop.exe`: verified `browser` navigation (`https://example.com` → `https://www.iana.org/help/example-domains`), `snapshot`, `get_elements`, `click_ref`, `screenshot`, `get_accessibility_tree`, `probe_dom`, and negative `click` (`ELEMENT_NOT_FOUND`).
- **Cleanup verified:** All temporary test workspaces (`tmp_path`), `cua-driver` sessions, `kryth-desktop.exe`, and `kryth-bridge*` processes terminated cleanly.
