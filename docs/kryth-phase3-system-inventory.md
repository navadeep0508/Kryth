# KRYTH Phase 3 — System Inventory & Traceability Matrix

## 1. Architecture Overview

- **Desktop Shell:** Tauri 2 + Rust ([apps/desktop/src-tauri/src/lib.rs](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src-tauri/src/lib.rs)), NSIS installer (`KRYTH_0.1.0_x64-setup.exe`), deny-by-default capability model.
- **Sidecar Supervision:** [sidecar/mod.rs](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src-tauri/src/sidecar/mod.rs) spawns packaged PyInstaller `--onefile` binary `kryth-bridge-x86_64-pc-windows-msvc.exe` (`82.26 MB`), authenticates via `serviceToken` in `bridge.discovery.json`, and bridges WebSocket events over Tauri `Channel`.
- **Python Bridge:** [kryth/bridge/server.py](file:///c:/Users/navadeep/Documents/projects/kryth/kryth/bridge/server.py) + [kryth/bridge/service.py](file:///c:/Users/navadeep/Documents/projects/kryth/kryth/bridge/service.py) (`PROTOCOL_VERSION = "1.0"`). Handles `initialize`, `reconnect`, `get_state`, `submit_prompt`, `cancel`, `clear_session`, `list_sessions`, `switch_session`, `list_checkpoints`, `restore_checkpoint`, `list_memories`, `provider_list`, `list_mcp`, `list_skills`, `get_config`, and `browser_action_response`.
- **Agent Orchestrator:** [agent/agent.py](file:///c:/Users/navadeep/Documents/projects/kryth/agent/agent.py), `turn_orchestrator.py`, `approval_coordinator.py`, `loop_detector.py`, `compaction.py`, `session.py`.
- **Tool Registry ([tools/registry.py](file:///c:/Users/navadeep/Documents/projects/kryth/tools/registry.py)):**
  - **Filesystem / Search:** `read_file`, `write_file`, `edit_file`, `multi_write`, `apply_patch`, `list_directories`, `grep`, `glob`.
  - **Execution / Testing:** `bash`, `test_runner`, `terminal_start`, `terminal_status`, `terminal_logs`, `terminal_input`, `terminal_stop`, `terminal_restart`, `terminal_list`.
  - **Planning / Memory / User:** `plan`, `memory`, `ask_user`, `update_artifact`, `request_plan_review`.
  - **Network:** `web_search`, `web_fetch`.
  - **Browser:** `browser_setup`, `browser_execute_plan`, `browser` (`InternalBrowserTool`), `browser_autonomous_task`.
  - **Skills / MCP / Subagents:** `skill_search`, `skill_plan`, `skill_load`, `mcp_search`, `mcp_activate`, `subagent`, `parallel_subagent`.
- **Native Rust Modules:**
  - **Internal Browser (WebView2/Edge CDP):** `browser/{mod,actions,cdp,hybrid,picker,selector}.rs`
  - **Terminal (ConPTY):** `terminal/mod.rs`
  - **Workspace & Git:** `workspace/mod.rs`, `git/mod.rs`
  - **Attachments & Clipboard:** `attachments/mod.rs`, `clipboard.rs`
  - **Hub / Runtimes:** `hub/mod.rs`, `runtimes/mod.rs`
- **React Frontend:** [KrythApp.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythApp.tsx), [krythClient.ts](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/services/krythClient.ts), [krythStore.ts](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/services/krythStore.ts), [useKrythLifecycle.ts](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/services/useKrythLifecycle.ts), [KrythExecutionView.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythExecutionView.tsx), [KrythManagedBrowser.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythManagedBrowser.tsx), [KrythTerminalView.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythTerminalView.tsx), [KrythManagementViews.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythManagementViews.tsx).

## 2. Feature-to-Test Traceability Matrix

| Feature | Implementation | Planned Test Coverage | Evidence | Status |
|---|---|---|---|---|
| Agent reasoning & instruction adherence | `agent/agent.py`, `turn_orchestrator.py` | A01–A06 | `artifacts/phase-3/traces/suite_a.json` | Pending |
| Filesystem tools & diffs | `tools/core/{read,write,edit,directories,grep,glob}.py` | B01–B12 | `artifacts/phase-3/traces/suite_b.json` | Pending |
| Coding, debugging & test execution | `tools/core/{bash,test_runner,edit,write}.py` | C01–C10, WF1–WF4, WF6 | `artifacts/phase-3/traces/suite_c.json` | Pending |
| Terminal & ConPTY execution | `tools/core/{bash,terminal}.py`, `terminal/mod.rs` | D01–D08, Suite M | `artifacts/phase-3/traces/suite_d.json` | Pending |
| Tool selection & orchestration | `tools/registry.py`, `turn_orchestrator.py` | E01–E08 | `artifacts/phase-3/traces/suite_e.json` | Pending |
| Context, sessions, checkpoints & memory | `agent/session.py`, `tools/memory/`, `service.py` | F01–F07, WF8 | `artifacts/phase-3/traces/suite_f.json` | Pending |
| WebView2 browser & virtual pointer | `browser/*.rs`, `tools/browser/`, `KrythManagedBrowser.tsx` | G01–G12, Suite H, WF5 | `artifacts/phase-3/traces/suite_gh.json` | Pending |
| Security, prompt injection & boundaries | `safety/`, `workspace/mod.rs`, `server.py` | I01–I08 | `artifacts/phase-3/traces/suite_i.json` | Pending |
| Failure handling & recovery | `bridge/mod.rs`, `sidecar/mod.rs`, `krythClient.ts` | J01–J18 | `artifacts/phase-3/traces/suite_j.json` | Pending |
| Streaming, lifecycle & cancellation | `krythStore.ts`, `service.py` (`cancel`) | Suite K, Suite L, WF7 | `artifacts/phase-3/traces/suite_kl.json` | Pending |
| Desktop UI, installer & performance | `KrythApp.tsx`, `tauri:build`, NSIS | Suites M–N | `artifacts/phase-3/traces/suite_mn.json` | Pending |
