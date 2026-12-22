# KRYTH Phase 2 — Trust-Based Permission Policy

**Date:** 2026-12-12  
**Repository:** `C:\Users\navadeep\Documents\projects\kryth`  
**Status:** Complete  

## 1. Design Philosophy

**Approve the objective, not every action.**

Once a user has authorized a task, KRYTH executes all ordinary, necessary, in-scope operations independently. Permission is requested rarely, intelligently, and only when justified. The system remains secure, bounded, observable, and cancellable.

## 2. Three Execution Levels

### Level 1 — Autonomous Operations (No Approval Required)

Once task authorization is granted, these operations execute without any per-action prompts:

| Category | Operations |
|----------|-----------|
| **Coding** | Read files, search code, analyze code, create/edit source files, refactor, generate components, fix bugs, run tests, run linters/formatters, type-check, build, inspect errors, retry failed builds, debug |
| **Terminal** | Run dev commands, execute project scripts, install from trusted manifests, run tests, inspect directories, read output, run dev servers, git status/diff/commit within scope |
| **Filesystem** | Read/create/edit/delete files within workspace, create folders, rename files, organize project files, generate documentation |
| **Browser** | Open websites, navigate, search, read docs, interact with controls, switch tabs, capture screenshots, research workflows |
| **Computer Use** | Mouse movement, clicking, typing, keyboard shortcuts, scrolling, window switching, inspect desktop state, normal app interaction |
| **Other** | Approved MCP tools, skills, connected integrations within scope, multi-step workflows |

### Level 2 — Conditional Approval (Ask When Risky or Out-of-Scope)

Ask only when an operation creates meaningful risk or falls outside current task authorization:

- Uploading private files to external services
- Accessing sensitive directories outside workspace
- Sending emails/messages
- Submitting forms with personal info
- Publishing code/documents
- Changing shared resources
- Running unfamiliar external scripts
- Installing untrusted packages
- Changing important project configuration outside task scope

**Policy:** The engine considers the user's original objective. If an operation is clearly part of the authorized task and already covered by its approval, do not ask again.

### Level 3 — Explicit Approval Required (Always)

Always preserve explicit approval for:

- Payments and financial transactions
- Purchases
- Sending money
- Destructive bulk deletion
- Permanent deletion of important data
- Public publishing and production deployment
- Administrator/elevated system operations
- Security policy changes
- Credential disclosure
- Irreversible actions with significant consequences
- Actions materially affecting other people or shared systems

**Never** bypass these safeguards in autonomous mode.

---

## 3. Task-Scoped Authorization

### TaskAuthorization Model

```python
@dataclass(frozen=True)
class TaskAuthorization:
    task_id: str              # Unique task identifier
    objective: str            # User's stated objective
    workspace: Path           # Authorized workspace directory
    allowed_categories: set[str]  # e.g. {"coding", "terminal", "filesystem", "browser", "computer_use"}
    restrictions: list[str]   # e.g. ["no_network", "no_delete", "read_only"]
    expires_at: datetime | None  # Optional expiration
    cancelled: bool = False   # Cancellation state
    created_at: datetime
```

### Authorization Flow

```
1. User states objective
2. Agent inspects workspace, determines needed operations
3. Agent requests task authorization (once)
4. User approves → TaskAuthorization created with task_id
5. Agent executes all Level 1 actions autonomously
6. Level 2/3 operations trigger conditional/explicit approval within task scope
7. Task completes → authorization expires
8. User clicks Stop → authorization cancelled, all execution stops
```

### Backend Validation (Mandatory)

- `TaskAuthorization` is validated in `ApprovalManager.check_approval()` on every tool call
- Frontend state alone is **never** sufficient to grant authorization
- `approval_manager.is_task_authorized(task_id, tool_name, action)` returns bool
- Cancellation propagates to all executors immediately

---

## 4. Permission Decision Matrix

| Operation Type | Task Authorized? | Risk Level | Decision |
|---------------|-----------------|------------|----------|
| Read file in workspace | Yes | LOW | APPROVED (autonomous) |
| Write file in workspace | Yes | LOW | APPROVED (autonomous) |
| Bash command in workspace | Yes | MEDIUM | APPROVED (autonomous) |
| Delete file in workspace | Yes | HIGH | NEEDS_CONFIRMATION (Level 2) |
| Publish to npm | Yes | CRITICAL | REJECTED (Level 3) |
| Access ~/.ssh/ | Yes | HIGH | NEEDS_CONFIRMATION (Level 2) |
| Computer use click | Yes | LOW | APPROVED (autonomous) |
| Computer use type_text | Yes | LOW | APPROVED (autonomous) |
| Browser navigate | Yes | LOW | APPROVED (autonomous) |
| Any action | No | Any | NEEDS_CONFIRMATION (task not authorized) |
| Any action | Cancelled | Any | REJECTED |

---

## 5. Unified ApprovalManager Interface

The existing `ApprovalManager` (`safety/approval.py`) is extended with:

```python
class ApprovalManager:
    # Task-scoped authorization
    def authorize_task(self, task_id: str, objective: str, workspace: Path,
                       allowed_categories: set[str], restrictions: list[str]) -> TaskAuthorization
    def is_task_authorized(self, task_id: str, tool_name: str, action: str) -> bool
    def cancel_task(self, task_id: str) -> None
    def is_task_cancelled(self, task_id: str) -> bool
    
    # Per-action check (uses task authorization first)
    def check_approval(self, context: ApprovalContext) -> ApprovalDecision
    
    # Existing S9-01 through S9-05 protections preserved
    def start_computer_use_session(self, session_id: str) -> None
    def stop_computer_use_session(self) -> None
    def cancel_computer_use_session(self) -> None
```

### Check Approval Logic (Updated)

```python
async def check_approval(self, context: ApprovalContext) -> ApprovalDecision:
    # 1. Read-only actions always approved
    if not context.is_mutating:
        return APPROVED
    
    # 2. CRITICAL always denied
    if assessment.denied:
        return REJECTED
    
    # 3. Credential paths always require confirmation
    if credentials:
        return NEEDS_CONFIRMATION
    
    # 4. HIGH risk always requires confirmation
    if assessment.risk is HIGH:
        return NEEDS_CONFIRMATION
    
    # 5. Check task-scoped authorization FIRST (before YOLO)
    if context.tool_name and context.task_id:
        if self.is_task_cancelled(context.task_id):
            return REJECTED
        if self.is_task_authorized(context.task_id, context.tool_name, ...):
            return APPROVED  # Task-authorized autonomous execution
    
    # 6. Computer use session check (existing S9-03)
    if context.tool_name == "computer_use" and context.is_mutating:
        if self.is_computer_use_cancelled():
            return REJECTED
        if self.is_computer_use_session_active():
            return APPROVED
        return NEEDS_CONFIRMATION
    
    # 7. Policy-based decisions (YOLO, AUTO, MANUAL, etc.)
    ...
```

---

## 6. Global Stop Mechanism

### `ApprovalManager.cancel_all_tasks()`

```python
def cancel_all_tasks(self) -> None:
    """Revoke all task authorizations and signal all executors to stop."""
    for task_id in self._active_task_ids:
        self._task_authorizations[task_id].cancelled = True
    self._audit("all_tasks_cancelled")
```

### Executor Integration

| Executor | Cancellation Integration |
|----------|-------------------------|
| `BrowserAutonomousExecutor` | `is_cancelled(task_id)` checked before each action |
| `CuaMcpRuntime` | `dispatch()` checks cancellation token |
| `BashTool` | Checks cancellation before subprocess spawn |
| `ToolRegistry.invoke()` | Checks task authorization before dispatch |
| `Agent` loop | Checks cancellation between turns |

---

## 7. Audit Trail

All authorization decisions are logged:

- `task_authorized` — task_id, objective, workspace, categories
- `task_authorized_denied` — task_id, reason
- `task_cancelled` — task_id, reason
- `action_auto_approved` — task_id, tool_name, action (Level 1)
- `action_approval_required` — task_id, tool_name, action, reason (Level 2/3)
- `action_rejected` — task_id, tool_name, action, reason

---

## 8. Files to Modify

| File | Change |
|------|--------|
| `safety/approval.py` | Add `TaskAuthorization`, `authorize_task()`, `is_task_authorized()`, `cancel_task()`, `is_task_cancelled()`, update `check_approval()` |
| `tools/registry.py` | Pass `task_id` through `ToolInvocation`, use task authorization in `invoke()` |
| `tools/computer_use/computer_use_tool.py` | Already returns `None` (autonomous) — no change needed |
| `tools/core/bash.py` | Integrate task authorization |
| `tools/browser/autonomous_executor.py` | Use task authorization instead of per-action permission |
| `tools/mcp/mcp_tool.py` | Use task authorization |
| `apps/desktop/src/hooks/useBridge.ts` | Handle task authorization events |
| `apps/desktop/src/App.tsx` | Show task progress, stop button |

---

## 9. Security Guarantees

| Guarantee | Implementation |
|-----------|---------------|
| LLM cannot self-approve | All approval decisions in backend `ApprovalManager` |
| No permanent unrestricted permissions | Task authorizations have expiration and cancellation |
| No secret exposure in logs | Credential paths redacted, S9-01 allowlist |
| No arbitrary high-impact operations | Level 3 always requires explicit approval |
| No workspace boundary bypass | `_outside_workspace_targets()` check |
| Cancellation honored | `is_task_cancelled()` checked before every dispatch |
| Backend enforcement | Frontend state never sufficient for authorization |

---

## 10. Frontend Integration Points

| Event | Frontend Action |
|-------|-----------------|
| `task_authorized` | Show task started indicator |
| `task_authorized_denied` | Show denial reason |
| `task_cancelled` | Show stopped indicator, clear computer use indicator |
| `action_auto_approved` | Silent (no UI) |
| `action_approval_required` | Show conditional approval dialog |
| `action_rejected` | Show rejection reason |

**ComputerUseIndicator** shows "KRYTH is using your computer" with Stop button when any computer_use task is active.

**Stop button** calls `cancelComputerUseSession()` and `cancel_all_tasks()` to revoke all authorization.

---

## 11. Migration Path (No Breaking Changes)

1. Existing `ApprovalManager.check_approval()` signature unchanged
2. Existing `ComputerUseTool.get_confirmation()` returns `None` (already autonomous)
3. New `authorize_task()` is additive
4. Existing S9-01 through S9-05 protections fully preserved
5. Browser permission manager can be gradually migrated to unified engine

---

**Next:** Phase 3 — Task-Level Authorization implementation across all execution subsystems.
