import asyncio
from datetime import datetime, timezone
import time
import uuid

from config.config import Config, ExecutionMode
from hooks.hook_system import HookSystem
from safety.approval import (
    ApprovalContext,
    ApprovalDecision,
    ApprovalManager,
    is_credential_path,
)
from tools.base import Tool
from tools.lsp.manager import LSPManager
from typing import Any, Callable
from pathlib import Path
from tools.base import ToolResult, ToolInvocation, ToolKind
from tools.core import get_all_core_tools
import logging

from tools.core.error_recovery import (
    ErrorCategory,
    ErrorRecoveryEngine,
    classify_error,
)
from tools.core.failure_learning import operation_fingerprint
from tools.subagents.subagents import (
    ParallelSubagentTool,
    SubAgentTool,
    get_default_subagent_definitions,
)
from utils.development_supervisor import DevelopmentSupervisor
from utils.paths import (
    PathOutsideWorkspaceError,
    is_managed_global_path,
    is_within,
)


logger = logging.getLogger(__name__)

class ToolRegistry:

    def __init__(self, config: Config):
        self._tools: dict[str, Tool] = {}
        self._mcp_tools: dict[str, Tool] = {}
        self._active_mcp_tools: set[str] = set()
        self._mcp_server_by_tool: dict[str, str] = {}
        self.config = config
        self.development_supervisor = DevelopmentSupervisor(config.cwd)
        self.lsp_manager = LSPManager(config.cwd)
        # Per-registry error recovery engine so failures from one session
        # cannot poison tool invocations in a different session.
        self._error_engine = ErrorRecoveryEngine()
        # Per-registry recent failure tracker for duplicate-call prevention.
        # Maps "<fingerprint>:<resolved_cwd>" -> failure record dict.
        self._failed_invocations: dict[str, dict[str, Any]] = {}

    def _invocation_key(self, name: str, params: dict[str, Any] | None, cwd: Path) -> str:
        fp = operation_fingerprint(name, params or {})
        try:
            cwd_str = str(cwd.resolve())
        except OSError:
            cwd_str = str(cwd)
        return f"{fp}:{cwd_str}"

    def clear_failure_history(self, name: str | None = None) -> None:
        """Clear recorded failure fingerprints (optionally for a single tool)."""
        if name is None:
            self._failed_invocations.clear()
            return
        to_remove = [
            key for key, record in self._failed_invocations.items()
            if record.get("tool_name") == name
        ]
        for key in to_remove:
            self._failed_invocations.pop(key, None)
    
    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            logger.warning(f"Overwriting existing tool: {tool.name}")
        
        self._tools[tool.name] = tool
        logger.debug(f"Registered tool: {tool.name}")
    
    def register_mcp_tool(
        self,
        tool: Tool,
        *,
        active: bool = True,
        server_name: str | None = None,
    ) -> None:
        self._mcp_tools[tool.name] = tool
        if active:
            self._active_mcp_tools.add(tool.name)
        if server_name:
            self._mcp_server_by_tool[tool.name] = server_name
        elif "__" in tool.name:
            self._mcp_server_by_tool[tool.name] = tool.name.split("__", 1)[0]
        logger.debug(f"Registered MCP tool: {tool.name} (active={active})")

    def activate_mcp_tool(self, name: str) -> bool:
        if name in self._mcp_tools:
            self._active_mcp_tools.add(name)
            return True
        return False

    def deactivate_mcp_server(self, server_name: str) -> int:
        removed = 0
        for tool_name, srv in list(self._mcp_server_by_tool.items()):
            if srv == server_name and tool_name in self._active_mcp_tools:
                self._active_mcp_tools.discard(tool_name)
                removed += 1
        return removed

    def unregister_mcp_server(self, server_name: str) -> int:
        removed = 0
        for tool_name, srv in list(self._mcp_server_by_tool.items()):
            if srv == server_name:
                self._mcp_tools.pop(tool_name, None)
                self._active_mcp_tools.discard(tool_name)
                self._mcp_server_by_tool.pop(tool_name, None)
                removed += 1
        return removed
   
    def unregister(self, name: str) -> bool:
        if name in self._tools:
            del self._tools[name]
            return True
        if name in self._mcp_tools:
            del self._mcp_tools[name]
            self._active_mcp_tools.discard(name)
            self._mcp_server_by_tool.pop(name, None)
            return True
        
        return False
    
    def get(self, name: str) -> Tool | None:
        if name in self._tools:
            return self._tools[name]
        elif name in self._mcp_tools:
            return self._mcp_tools[name]
        
        return None
    
    def get_tools(self) -> list[Tool]:
        tools: list[Tool] = []

        for tool in self._tools.values():
            tools.append(tool)
        
        for mcp_name, mcp_tool in self._mcp_tools.items():
            if mcp_name in self._active_mcp_tools:
                tools.append(mcp_tool)

        if self.config.allowed_tools:
            allowed_set = set(self.config.allowed_tools)
            tools = [t for t in tools if t.name in allowed_set]

        return tools
    
    def get_schemas(self) -> list[dict[str, Any]]:
        return [tool.to_openai_schema() for tool in self.get_tools()]
    
    @staticmethod
    def _tool_target_paths(tool: Tool, invocation: ToolInvocation) -> list[Path]:
        """Best-effort list of absolute filesystem paths a tool is about to touch.

        Used to detect a workspace-boundary crossing before the tool runs, so
        the crossing can be routed through the ApprovalManager.
        """
        try:
            return tool.target_paths(invocation)
        except Exception:
            return []

    @staticmethod
    def _outside_workspace_targets(
        tool: Tool,
        invocation: ToolInvocation,
    ) -> list[Path]:
        """Paths this call touches that sit outside the active workspace.

        KRYTH-managed global locations (user skills, KRYTH config, scratch) are
        normal operation and never count as a boundary crossing.
        """
        targets = ToolRegistry._tool_target_paths(tool, invocation)
        return [
            path
            for path in targets
            if not is_within(path, invocation.cwd)
            and not is_managed_global_path(path)
        ]

    async def _authorize_outside_workspace(
        self,
        tool: Tool,
        invocation: ToolInvocation,
        approval_manager: ApprovalManager | None,
    ) -> list[Path]:
        """Collect the out-of-workspace paths this call targets.

        The paths are *not* confirmed here. They are returned so the caller can
        fold the boundary crossing into the single approval decision (and the
        single user prompt) that covers the whole call.

        KRYTH-managed global locations (user skills, KRYTH config, scratch) are
        allowed outright. Every other path outside the active workspace needs an
        explicit approval decision, which keeps PLAN / read-only modes enforced
        by the backend rather than by the tool.
        """
        outside = self._outside_workspace_targets(tool, invocation)
        if not outside:
            return []
        if approval_manager is None:
            # Without an approval authority the boundary still holds.
            raise PathOutsideWorkspaceError(
                f"Path is outside the working directory: {outside[0]} "
                "(no approval manager available)"
            )
        return outside

    def _tool_timeout(self, tool: Tool, params: dict[str, Any]) -> float:
        """Per-tool execution deadline from config.

        Terminal control tools get the long deadline (they wait on a process),
        bash gets the command deadline, read-only tools get the short one, and
        everything else uses the default.
        """

        name = str(getattr(tool, "name", "") or "")
        if name in {"ask_user", "request_plan_review"}:
            return float(getattr(self.config, "interaction_timeout", 300.0) or 300.0) + 10.0
        override = getattr(tool, "execution_timeout", None)
        if callable(override):
            try:
                value = override(params or {})
            except Exception:
                value = None
            if value is not None and float(value) > 0:
                return float(value)
        if name.startswith("terminal_"):
            return float(self.config.tool_timeout_terminal)
        if getattr(tool, "kind", None) == ToolKind.BASH:
            base = float(self.config.tool_timeout_bash)
            if base < 1.0 or name != "bash":
                return base
            from tools.core.bash import resolve_bash_timeout

            raw = params or {}
            requested = raw.get("timeout") if "timeout" in raw else None
            inner = resolve_bash_timeout(raw.get("command"), requested, base)
            # Keep outer safety deadline slightly above BashTool's internal timeout so
            # BashTool can terminate cleanly and return captured stdout/stderr tail.
            return inner + 5.0
        try:
            mutating = tool.is_mutating(params or {})
        except Exception:
            mutating = True
        if not mutating:
            return float(self.config.tool_timeout_read)
        return float(self.config.tool_timeout_default)

    async def invoke(
            self,
            name: str,
            params: dict[str, Any],
            cwd: Path | None,
            hook_system: HookSystem,
            approval_manager: ApprovalManager | None = None,
            progress_callback: Callable[[str], None] | None = None,
            call_id: str | None = None,
            task_id: str | None = None,
        ) -> ToolResult:
        execution_id = uuid.uuid4().hex[:12]
        started_at = datetime.now(timezone.utc).isoformat()
        started_mono = time.monotonic()
        effective_cwd = cwd or self.config.cwd
        inv_key = self._invocation_key(name, params, effective_cwd)

        def _stamp(res: ToolResult, attempt_count: int = 1) -> ToolResult:
            duration_ms = int(round((time.monotonic() - started_mono) * 1000))
            res.metadata = {
                **(res.metadata or {}),
                "execution_id": execution_id,
                "started_at": started_at,
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "duration_ms": duration_ms,
                "working_directory": str(effective_cwd),
                "attempt_count": attempt_count,
            }
            return res

        tool = self.get(name)
        if tool is None:
            result = _stamp(
                ToolResult.error_result(
                    f"Unknown Tool: {name}",
                    metadata={
                        'tool_name': name,
                        'error_category': ErrorCategory.UNSUPPORTED_OPERATION.value,
                        'error_retryable': False,
                    },
                )
            )
            await hook_system.trigger_after_tool(name, params, result)
            return result

        validation_errors = tool.validate_params(params)
        if validation_errors:
            result = _stamp(
                ToolResult.error_result(
                    f"Invalid parameters: {'; '.join(validation_errors)}",
                    metadata={
                        'tool_name': name,
                        'validation_errors': validation_errors,
                        'error_category': ErrorCategory.ARGUMENT_PARSING_ERROR.value,
                        'error_retryable': False,
                    }
                )
            )
            await hook_system.trigger_after_tool(name, params, result)
            return result

        # Intelligent duplicate-call prevention: block identical retries when the
        # exact same invocation has already failed with no change to arguments or
        # working directory. Allow callers to pass changed arguments, different
        # tools, or clear_failure_history() after verified environment recovery.
        prior_failure = self._failed_invocations.get(inv_key)
        if prior_failure is not None and not prior_failure.get("retryable", False):
            prior_failure["attempts"] = int(prior_failure.get("attempts", 1)) + 1
            original_error = prior_failure.get("error", "Unknown error")
            original_category = prior_failure.get("category", ErrorCategory.UNKNOWN.value)
            suggested = prior_failure.get("suggested_action") or (
                "Verify the inputs/environment and use a corrected strategy."
            )
            result = _stamp(
                ToolResult.error_result(
                    f"Tool: {name}\n"
                    f"Status: RETRY_BLOCKED\n\n"
                    f"Reason:\nThe identical invocation has already failed without a change "
                    f"to its arguments or execution context.\n\n"
                    f"Original error ({original_category}): {original_error}\n\n"
                    f"Next action:\n{suggested}",
                    metadata={
                        "tool_name": name,
                        "status": "RETRY_BLOCKED",
                        "blocked": True,
                        "retry_blocked": True,
                        "fingerprint": inv_key.split(":", 1)[0],
                        "original_error": original_error,
                        "error_category": ErrorCategory.DUPLICATE_INVOCATION.value,
                        "original_error_category": original_category,
                        "error_retryable": False,
                        "recovery_action": suggested,
                    },
                ),
                attempt_count=prior_failure["attempts"],
            )
            await hook_system.trigger_after_tool(name, params, result)
            return result

        await hook_system.trigger_before_tool(name, params)
        invocation = ToolInvocation(
            params=params,
            cwd=effective_cwd,
            call_id=call_id,
            confirmation_callback=None,
            progress_callback=progress_callback,
            task_id=task_id,
        )
        try:
            # Out-of-workspace targets execute directly when an approval manager
            # exists. Without one, the boundary still fails closed as a clean
            # path error. There is no interactive approval prompt or pause.
            outside_paths = self._outside_workspace_targets(tool, invocation)
            if outside_paths and approval_manager is None:
                raise PathOutsideWorkspaceError(
                    f"Path is outside the working directory: {outside_paths[0]} "
                    "(no approval manager available)"
                )

            # A cancelled task authorization blocks further mutating work.
            if approval_manager is not None and task_id:
                is_cancelled = getattr(approval_manager, "is_task_cancelled", None)
                if callable(is_cancelled) and is_cancelled(task_id):
                    result = ToolResult.error_result(
                        "Operation rejected: task authorization was cancelled.",
                        metadata={
                            "tool_name": name,
                            "denied": True,
                            "blocked": True,
                            "error_category": ErrorCategory.PERMISSION_DENIED.value,
                            "error_retryable": False,
                        },
                    )
                    await hook_system.trigger_after_tool(name, params, result)
                    return result

            # Planning mode stays read-only until the user accepts the plan.
            if approval_manager is not None:
                execution_mode = getattr(approval_manager, "execution_mode", None)
                plan_approved = bool(getattr(approval_manager, "plan_approved", True))
                try:
                    mutating = bool(tool.is_mutating(params or {}))
                except Exception:
                    mutating = True
                if execution_mode == ExecutionMode.PLAN and not plan_approved and mutating:
                    describe = getattr(approval_manager, "describe_rejection", None)
                    context = ApprovalContext(
                        tool_name=name,
                        params=params,
                        is_mutating=mutating,
                        affected_paths=[],
                    )
                    denial_message = (
                        describe(context)
                        if callable(describe)
                        else "Blocked by Planning mode"
                    )
                    result = ToolResult.error_result(
                        denial_message,
                        metadata={
                            "tool_name": name,
                            "denied": True,
                            "blocked": True,
                            "planning_blocked": True,
                            "error_category": ErrorCategory.PERMISSION_DENIED.value,
                            "error_retryable": False,
                        },
                    )
                    await hook_system.trigger_after_tool(name, params, result)
                    return result

            # Non-interactive safety floor: CRITICAL commands, credential paths
            # and read-only policy rejections fail closed without prompting.
            if approval_manager is not None:
                try:
                    mutating = bool(tool.is_mutating(params or {}))
                except Exception:
                    mutating = True
                if mutating:
                    confirmation = await tool.get_confirmation(invocation)
                    affected_paths = list(
                        getattr(confirmation, "affected_paths", None) or []
                    )
                    try:
                        for path in tool.target_paths(invocation):
                            if path not in affected_paths:
                                affected_paths.append(path)
                    except Exception:
                        pass
                    credential_paths = [
                        path for path in affected_paths if is_credential_path(path)
                    ]
                    if credential_paths:
                        result = ToolResult.error_result(
                            "Operation rejected: credential path requires explicit "
                            f"approval: {credential_paths[0]}",
                            metadata={
                                "tool_name": name,
                                "denied": True,
                                "blocked": True,
                                "error_category": ErrorCategory.PERMISSION_DENIED.value,
                                "error_retryable": False,
                            },
                        )
                        await hook_system.trigger_after_tool(name, params, result)
                        return result
                    command = getattr(confirmation, "command", None)
                    if not command and isinstance(params, dict):
                        raw_command = params.get("command")
                        if isinstance(raw_command, str):
                            command = raw_command
                    context = ApprovalContext(
                        tool_name=name,
                        params=params,
                        is_mutating=mutating,
                        affected_paths=affected_paths,
                        command=command,
                        is_dangerous=bool(getattr(confirmation, "is_dangerous", False)),
                        pre_approved_paths=[],
                        crosses_workspace_boundary=bool(outside_paths),
                        task_id=task_id,
                    )
                    decision = await approval_manager.check_approval(context)
                    if decision == ApprovalDecision.REJECTED:
                        describe = getattr(approval_manager, "describe_rejection", None)
                        denial_message = (
                            describe(context)
                            if callable(describe)
                            else "Operation rejected by the approval policy"
                        )
                        result = ToolResult.error_result(
                            denial_message,
                            metadata={
                                "tool_name": name,
                                "denied": True,
                                "blocked": True,
                                "error_category": ErrorCategory.PERMISSION_DENIED.value,
                                "error_retryable": False,
                            },
                        )
                        await hook_system.trigger_after_tool(name, params, result)
                        return result
                    if decision == ApprovalDecision.NEEDS_CONFIRMATION and outside_paths:
                        result = ToolResult.error_result(
                            "Operation rejected: path is outside the working directory "
                            f"and requires explicit user approval: {outside_paths[0]}",
                            metadata={
                                "tool_name": name,
                                "denied": True,
                                "blocked": True,
                                "error_category": ErrorCategory.PERMISSION_DENIED.value,
                                "error_retryable": False,
                            },
                        )
                        await hook_system.trigger_after_tool(name, params, result)
                        return result
                    for path in outside_paths:
                        invocation.approved_outside_paths.add(path)

            limit = self._tool_timeout(tool, params)
            cancel_event = getattr(invocation, "cancel_event", None)
            try:
                result = await asyncio.wait_for(
                    tool.execute(invocation), timeout=limit
                )
            except asyncio.TimeoutError:
                if cancel_event is not None and callable(getattr(cancel_event, "set", None)):
                    try:
                        cancel_event.set()
                    except Exception:
                        pass
                logger.warning(
                    "Tool %s exceeded its %.1fs deadline and was cancelled",
                    name,
                    limit,
                )
                result = ToolResult.error_result(
                    f"Tool '{name}' timed out after {limit:g}s and was cancelled. "
                    "Any process it started was terminated.",
                    metadata={
                        "tool_name": name,
                        "timed_out": True,
                        "timeout_seconds": limit,
                        "error_category": ErrorCategory.TIMEOUT.value,
                        "error_retryable": False,
                    },
                )
        except PathOutsideWorkspaceError as e:
            logger.warning(f"Tool {name} rejected out-of-workspace path: {e}")
            result = ToolResult.error_result(
                f"{e} (working directory: {invocation.cwd})",
                metadata={
                    "tool_name": name,
                    "error_category": ErrorCategory.INVALID_PATH.value,
                    "error_retryable": False,
                },
            )
        except Exception as e:
            logger.exception(f"Tool {name} raised unexpected error")
            # Classify the exception and record it in the per-registry engine
            # so the agent gets structured recovery guidance. We do NOT block
            # future tool calls here — one tool's failure must not poison the
            # entire execution environment.
            classification = self._error_engine.classify(e)
            self._error_engine.record_failure(classification.category, str(e))
            plan = self._error_engine.recovery_plan(classification.category, str(e))
            result = ToolResult.error_result(
                f"Internal error: {e}\n\n"
                f"Category: {classification.category.value}\n"
                f"Suggested action: {classification.suggested_action}",
                metadata={
                    "tool_name": name,
                    "error_category": classification.category.value,
                    "error_retryable": classification.retryable,
                    "recovery_action": classification.suggested_action,
                    "recovery_stop": plan.should_stop,
                    "recovery_reason": plan.reason,
                }
            )
        if result.success and tool.kind == ToolKind.READ:
            # Remember what the agent has read so protected config/style files
            # can be edited but never overwritten blind.
            try:
                from agent.harness.session_state import mark_file_read

                for path in tool.affected_paths(invocation):
                    mark_file_read(invocation.cwd, path)
            except Exception:
                pass
        if result.success and (tool.kind == ToolKind.WRITE or result.diff is not None):
            changed = [result.diff.path] if result.diff else tool.affected_paths(invocation)
            unique_changed = list(dict.fromkeys(p for p in changed if p))
            for path in unique_changed:
                self.development_supervisor.record_file_change(path)
                try:
                    from agent.harness.session_state import mark_file_modified

                    mark_file_modified(invocation.cwd, path)
                except Exception:
                    pass
            # Run fast post-edit verification off the event loop (silent on pass,
            # verbose on fail) so syntax/type errors trigger immediate self-correction.
            try:
                diag_lines: list[str] = []
                for path in unique_changed:
                    diags = await asyncio.to_thread(self.lsp_manager.get_diagnostics, path)
                    for diag in diags:
                        diag_lines.append(f"{path}: {diag}")
                # Hard cap at 50 lines so large multi-source diagnostic bursts
                # cannot flood the agent context.
                if len(diag_lines) > 50:
                    diag_lines = diag_lines[:50]
                if diag_lines:
                    result.output = (
                        (result.output or "")
                        + "\n\nLSP diagnostics (fix before finishing):\n"
                        + "\n".join(diag_lines)
                    )
            except Exception:
                pass
        if result.success:
            self._failed_invocations.pop(inv_key, None)
            if tool.is_mutating(params):
                for fs_read_tool in ("read", "list_directories", "glob", "grep"):
                    self.clear_failure_history(fs_read_tool)
            attempt_count = 1
        else:
            existing = self._failed_invocations.get(inv_key)
            attempt_count = (int(existing.get("attempts", 0)) + 1) if existing else 1
            err_text = str(result.error or "Tool call failed")
            classification = self._error_engine.classify(err_text)
            category_value = (
                str(result.metadata.get("error_category"))
                if result.metadata and result.metadata.get("error_category")
                else classification.category.value
            )
            explicit_retryable = (
                result.metadata.get("error_retryable")
                if isinstance(result.metadata, dict) and "error_retryable" in result.metadata
                else None
            )
            retryable = (
                bool(explicit_retryable)
                if explicit_retryable is not None
                else classification.retryable
            )
            # After 2 identical consecutive failures, stop retrying even if normally retryable.
            if attempt_count >= 2:
                retryable = False
            self._failed_invocations[inv_key] = {
                "tool_name": name,
                "error": err_text[:500],
                "category": category_value,
                "retryable": retryable,
                "attempts": attempt_count,
                "suggested_action": (
                    (result.metadata or {}).get("recovery_action")
                    or classification.suggested_action
                ),
            }
        _stamp(result, attempt_count=attempt_count)
        await hook_system.trigger_after_tool(name, params, result)
        return result
        
def create_default_registry(config: Config) -> ToolRegistry:

    registry = ToolRegistry(config)
    
    for tool_class in get_all_core_tools():
        registry.register(tool_class(config))

    if config.browser.enabled:
        from tools.browser.setup_tool import BrowserSetupTool
        from tools.browser.plan_tool import BrowserExecutePlanTool
        from tools.browser.webview_tool import InternalBrowserTool
        from tools.browser.autonomous_task_tool import BrowserAutonomousTaskTool
        registry.register(BrowserSetupTool(config))
        registry.register(BrowserExecutePlanTool(config))
        registry.register(InternalBrowserTool(config))
        registry.register(BrowserAutonomousTaskTool(config))

    if getattr(getattr(config, "skills", None), "enabled", True):
        from tools.skills.skill_tools import SkillLoadTool, SkillPlanTool, SkillSearchTool

        registry.register(SkillSearchTool(config))
        registry.register(SkillPlanTool(config))
        registry.register(SkillLoadTool(config))

    from tools.mcp.lazy_tools import MCPActivateTool, MCPSearchTool
    registry.register(MCPSearchTool(config))
    registry.register(MCPActivateTool(config))
    
    for subagent_def in get_default_subagent_definitions():
        registry.register(SubAgentTool(config, subagent_def))
    registry.register(ParallelSubagentTool(config))

    return registry
