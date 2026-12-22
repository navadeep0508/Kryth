# KRYTH Phase 1 — Full-System Execution Architecture Audit

**Date:** 2026-12-12  
**Repository:** `C:\Users\navadeep\Documents\projects\kryth`  
**Status:** Complete  

## Objective

Perform a complete audit of the KRYTH execution architecture to identify every execution subsystem, its permission model, autonomy level, and gaps that prevent genuinely autonomous operation.

## 1. Subsystem Inventory

### 1.1 Main AI Agent & Orchestration

| Component | File(s) | Role |
|-----------|---------|------|
| `Agent` class | `agent/agent.py` | Top-level agent loop: PLAN → EXECUTE → OBSERVE → VERIFY → RECOVER → CONTINUE → COMPLETE |
| `Session` class | `agent/session.py` | Per-workspace session: tool registry, bridge, browser manager, MCP manager, approval manager, context manager |
| `ActionLoopGuard` | `agent/harness/loop_guard.py` | Detects repeated failing calls and oscillating error signatures |
| `PostWriteVerifier` / `TestRunResult` | `agent/harness/verification.py` | Post-write verification: static checks, unit tests, DOM audit |
| `ExecutionRecorder` | `utils/execution_record.py` | Records execution traces |

**Autonomy level:** PARTIAL — The agent loop exists but action execution requires per-action approval through `ApprovalManager.check_approval()` for most mutating tools.

**LLM continuation:** Yes — the agent loop continues after tool responses via `async for ev in agent.run(...)`.

**Recovery:** YES — `ActionLoopGuard` detects repeated failures; `ErrorRecoveryEngine` classifies errors and suggests recovery.

---

### 1.2 Tool Registration & Dispatch

| Component | File(s) | Role |
|-----------|---------|------|
| `ToolRegistry` | `tools/registry.py` | Central tool registry: registers tools, MCP tools, dispatches invocations, enforces workspace boundaries, applies `ApprovalManager` checks |
| `Tool` base class | `tools/base.py` | Abstract base: `execute()`, `get_confirmation()`, `is_mutating()`, `validate_params()` |
| `create_default_registry()` | `tools/registry.py` | Registers all core tools, browser tools, CUA tool, skill tools, MCP tools, subagent tools |

**Autonomy level:** PARTIAL — Tool dispatch routes through `ApprovalManager.check_approval()` which requires confirmation for mutating actions unless a session is active.

**Permission model:** Deny-by-default for mutating actions unless approved via `ApprovalManager`.

---

### 1.3 LLM Provider Integration

| Component | File(s) | Role |
|-----------|---------|------|
| `LLMClient` | `client/llm_client.py` | OpenAI-compatible LLM client with retry logic, rate-limit classification, token counting |
| `ModelConfig` | `config/config.py` | Model configuration: name, temperature, context_window, max_output_tokens, tier |

**Autonomy level:** FULL — LLM calls are fully autonomous with retry logic for rate limits and connection errors.

---

### 1.4 Terminal & Shell Execution

| Component | File(s) | Role |
|-----------|---------|------|
| `BashTool` | `tools/core/bash.py` | Shell command execution with risk classification, working directory, timeout |
| `run_git()` | `apps/desktop/src-tauri/src/git/mod.rs` | Rust-side git command execution |
| `PersistentTerminal` | `tools/core/persistent_terminal.py` | Long-running terminal sessions |

**Risk classification:** `tools/core/command_risk.py` — `run_git()` uses `Command::new("git")` with `CREATE_NO_WINDOW` flag.

**Autonomy level:** PARTIAL — Commands go through `ApprovalManager.check_approval()`; HIGH/CRITICAL always require confirmation; MEDIUM/LOW depend on policy.

---

### 1.5 File Read/Write/Edit

| Component | File(s) | Role |
|-----------|---------|------|
| File tools | `tools/core/` | File read, write, edit, diff operations |
| `ShadowGitManager` | `agent/session.py` | Shadow git for workspace snapshots |

**Autonomy level:** PARTIAL — File mutations require approval unless under an active plan or session.

---

### 1.6 Git & Source Control

| Component | File(s) | Role |
|-----------|---------|------|
| `run_git()` | `apps/desktop/src-tauri/src/git/mod.rs` | Rust-side git command execution with `CREATE_NO_WINDOW` |
| `ShadowGitManager` | `agent/session.py` | Workspace snapshots for checkpoint/restore |

**Autonomy level:** PARTIAL — Git operations go through approval; destructive operations (reset, discard) require confirmation.

---

### 1.7 Browser Automation

| Component | File(s) | Role |
|-----------|---------|------|
| `BrowserAutonomousExecutor` | `tools/browser/autonomous_executor.py` | Full browser task execution loop: observe → plan → execute → verify → recover |
| `BrowserAutonomousTaskTool` | `tools/browser/autonomous_task_tool.py` | Tauri tool wrapper for browser tasks |
| `BrowserPermissionManager` | `tools/browser/permission_manager.py` | Permission checks for browser actions |

**Autonomy level:** HIGH — Has its own execution loop with observe/plan/execute/verify/recover cycles, but still requires permission checks per action.

---

### 1.8 Native Computer Use / CUA Driver

| Component | File(s) | Role |
|-----------|---------|------|
| `ComputerUseTool` | `tools/computer_use/computer_use_tool.py` | Native desktop automation via CUA Driver MCP |
| `CuaMcpRuntime` | `tools/computer_use/mcp_runtime.py` | MCP stdio client for cua-driver |
| `cua-driver.exe` | Bundled binary | CUA Driver 0.74.10 |

**Autonomy level:** PARTIAL — Was requiring per-action confirmation; now fixed to return `None` from `get_confirmation()` for full autonomy. Still requires `start_computer_use` session approval once per session.

---

### 1.9 MCP Servers & Tools

| Component | File(s) | Role |
|-----------|---------|------|
| `MCPManager` | `tools/mcp/manager.py` | Lazy-loading MCP connection pool with disk tool catalog cache |
| `MCPClient` | `tools/mcp/client.py` | MCP stdio client |
| `MCPTool` | `tools/mcp/mcp_tool.py` | MCP tool adapter with outcome classification |

**Autonomy level:** PARTIAL — MCP tools connect on demand; require approval via `ApprovalManager`.

---

### 1.10 Skills & Workflows

| Component | File(s) | Role |
|-----------|---------|------|
| Skill tools | `tools/skills/skill_tools.py` | Skill search, plan, load |
| Sub-agent tools | `tools/subagents/subagents.py` | Sub-agent spawning |

**Autonomy level:** PARTIAL — Skills go through standard approval flow.

---

### 1.11 Project & Workspace Management

| Component | File(s) | Role |
|-----------|---------|------|
| `Config` | `config/config.py` | Application configuration |
| `validate_workspace()` | `context/workspace.py` | Workspace validation |
| `DevelopmentSupervisor` | `utils/development_supervisor.py` | Task state management (IDLE, ACTIVE, COMPLETED, FAILED, etc.) |

**Autonomy level:** FULL — Workspace management is automatic.

---

### 1.12 Background & Long-Running Tasks

| Component | File(s) | Role |
|-----------|---------|------|
| `BrowserAutonomousExecutor` | `tools/browser/autonomous_executor.py` | Long-running browser tasks with checkpoints |
| `DevelopmentSupervisor` | `utils/development_supervisor.py` | Task state tracking |

**Autonomy level:** PARTIAL — Background tasks exist but require per-action approval.

---

### 1.13 Memory & Context Management

| Component | File(s) | Role |
|-----------|---------|------|
| `ContextManager` | `context/manager.py` | Context window management, compaction |
| `PersistentMemoryStore` | `tools/memory/store.py` | Cross-session persistent memory |
| `LoopDetector` | `context/loop_detector.py` | Detects repeated failing patterns |

**Autonomy level:** FULL — Context management is automatic.

---

### 1.14 Task Planning & Progress Tracking

| Component | File(s) | Role |
|-----------|---------|------|
| `TaskCompletionGate` | `agent/harness/verification.py` | Post-write verification gate |
| `DevelopmentSupervisor` | `utils/development_supervisor.py` | Task state machine |
| Artifact system | `agent/session.py` | Task/implementation plan/walkthrough artifacts |

**Autonomy level:** PARTIAL — Planning requires explicit `plan_approved` gate in PLAN mode.

---

## 2. Permission System Analysis

### Current Approval Flow

```
Tool invocation → ToolRegistry.invoke() → ApprovalManager.check_approval() → 
  → user confirmation (if NEEDS_CONFIRMATION) → tool.execute()
```

### Existing Security Controls (S9-01 through S9-05)

| Finding | Implementation | Status |
|---------|---------------|--------|
| S9-01 Bridge token isolation | `build_cua_child_env()` allowlist strips `KRYTH_BRIDGE_TOKEN` | ✅ Implemented |
| S9-02 Binary integrity | `locate_cua_driver_binary_with_tried()` RECORD hash check | ✅ Implemented |
| S9-03 Approval signatures | `_confirmation_signature()` expanded with action params | ✅ Implemented |
| S9-04 Target-window scoping | Targeting policy in `computer_use_tool.py` | ✅ Implemented |
| S9-05 Process cleanup | `_stop_cua_runtime()` on workspace switch | ✅ Implemented |

### Permission Duplication Issues

1. **`ApprovalManager`** (`safety/approval.py`) — Central approval authority with `check_approval()`
2. **`BrowserPermissionManager`** (`tools/browser/permission_manager.py`) — Separate browser permission system
3. **`CuaMcpRuntime.dispatch()`** (`tools/computer_use/mcp_runtime.py`) — CUA-specific dispatch with its own validation
4. **`ToolRegistry.invoke()`** — Orchestrates approval via `ApprovalManager`

**Problem:** Multiple parallel permission systems with inconsistent behavior. The browser executor has its own `permission_manager.check()` flow separate from `ApprovalManager`.

---

## 3. Autonomy Gaps

| Gap | Location | Impact |
|-----|----------|--------|
| Per-action confirmation for computer_use | `computer_use_tool.py:get_confirmation()` | Fixed — now returns None for all actions |
| Per-action confirmation for file edits | `ApprovalManager.check_approval()` | Requires user confirmation for each mutating file operation |
| Per-action confirmation for terminal commands | `ApprovalManager.check_approval()` | Requires user confirmation for each bash command |
| Plan gate in PLAN mode | `ApprovalManager.check_approval()` | Requires explicit plan approval before any workspace mutation |
| No task-scoped authorization | Across all subsystems | Each tool call is authorized independently; no task-level "approve once, run many" |
| No global Stop mechanism | Across all subsystems | No unified way to cancel all running operations |
| No task persistence across restarts | `Session.reset()` / `Session.resume()` | Limited — checkpoint exists but not integrated with task lifecycle |

---

## 4. Recommendations for Phase 2 (Trust-Based Permission Policy)

1. **Unified permission engine:** Consolidate `ApprovalManager`, `BrowserPermissionManager`, and CUA-specific checks into a single `TrustEngine` with task-scoped authorization.
2. **Task-level authorization:** Introduce `TaskAuthorization` with task ID, objective, allowed operations, expiration, and cancellation state.
3. **Level-based approval:**
   - Level 1 (Autonomous): Ordinary coding, terminal, filesystem, browser, computer use within approved task scope
   - Level 2 (Conditional): Uploading private files, sending emails, publishing code, changing shared resources
   - Level 3 (Explicit): Payments, purchases, destructive bulk deletion, production deployment, admin operations
4. **Backend enforcement:** All approval decisions must be enforced in Python/Rust backend, never frontend-only.
5. **Global Stop:** Single `cancel_all_tasks()` that propagates to all executors.

---

## 5. Files to Modify (Implementation Plan)

| Priority | File | Change |
|----------|------|--------|
| 1 | `safety/approval.py` | Add task-scoped authorization, task ID validation, Level 1 auto-approval for ordinary operations |
| 2 | `tools/registry.py` | Use task-scoped approval instead of per-call `check_approval()` |
| 3 | `tools/computer_use/computer_use_tool.py` | Already returns None for all actions (autonomous) |
| 4 | `tools/core/bash.py` | Integrate with task-scoped approval |
| 5 | `tools/browser/autonomous_executor.py` | Use unified approval engine |
| 6 | `tools/mcp/mcp_tool.py` | Use unified approval engine |
| 7 | `apps/desktop/src/hooks/useBridge.ts` | Handle task authorization events |
| 8 | `apps/desktop/src/App.tsx` | Show task progress, stop button, computer use indicator |

---

## 6. Conclusion

KRYTH has a solid foundation with:
- A working `ApprovalManager` with S9-01 through S9-05 protections
- A `ToolRegistry` that dispatches through approval
- A `BrowserAutonomousExecutor` with observe/plan/execute/verify/recover
- `ComputerUseTool` now returns `None` from `get_confirmation()` (autonomous)
- `CuaMcpRuntime` with binary integrity verification

**Key missing pieces:**
1. Task-scoped authorization (approve once, execute many)
2. Unified permission engine across all subsystems
3. Global Stop mechanism
4. Frontend UI for task progress and stop button
5. End-to-end autonomy verification

**Next:** Phase 2 — Create `docs/architecture/trust-based-permission-policy.md` defining the three-level permission system.
