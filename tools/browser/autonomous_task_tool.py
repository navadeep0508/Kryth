"""Tool exposing KRYTH Browser 3.0 autonomous tasks to the agent loop.

Wraps ``BrowserAutonomousExecutor`` + ``LLMBrowserPlanner`` so the normal
agent can invoke a browser task as a single tool call. The executor remains
the authority for execution and permission enforcement.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from config.config import Config
from tools.base import ExecutionStatus, Tool, ToolConfirmation, ToolInvocation, ToolKind, ToolResult
from tools.browser.autonomous_executor import BrowserAutonomousExecutor
from tools.browser.interaction_request import BrowserInteractionRegistry
from tools.browser.llm_planner import LLMBrowserPlanner
from tools.browser.manager import BrowserManager, BROWSER_MCP_SERVER_NAME
from tools.browser.permission_manager import BrowserPermissionManager
from tools.browser.task_state import BrowserTaskManager
from tools.browser.webview_tool import InternalBrowserTool


class BrowserAutonomousTaskParams:
    pass


from pydantic import BaseModel, Field


class BrowserAutonomousTaskInput(BaseModel):
    goal: str = Field(..., description="Natural-language browser task goal.")
    max_actions: int = Field(default=30, ge=1, le=200)
    backend: str | None = Field(default=None, description="Optional browser backend.")


class BrowserAutonomousTaskTool(Tool):
    name = "browser_autonomous_task"
    description = (
        "Run an autonomous browser task with LLM planning, permission enforcement, "
        "verification, pause/resume and checkpointing. Use for multi-step browser "
        "goals that need observation and re-planning. The executor is the authority "
        "for browser action execution."
    )
    kind = ToolKind.MCP
    schema = BrowserAutonomousTaskInput

    def __init__(self, config: Config, browser_manager: BrowserManager | None = None) -> None:
        super().__init__(config)
        self._browser_manager = browser_manager
        self._approval_manager: Any = None
        self._llm_client: Any = None
        self._planner_factory: Callable[[Any], Any] | None = None
        self._task_manager = BrowserTaskManager()
        self._permission_manager = BrowserPermissionManager()
        self._interaction_registry = BrowserInteractionRegistry()
        self._internal_browser_tool: InternalBrowserTool | None = None
        self._shared_executor: BrowserAutonomousExecutor | None = None
        self._emit = None

    def set_browser_manager(self, manager: BrowserManager) -> None:
        self._browser_manager = manager

    def set_approval_manager(self, approval_manager: Any) -> None:
        self._approval_manager = approval_manager
        self._permission_manager._confirmation_callback = None
        setter = getattr(self._permission_manager, "set_approval_manager", None)
        if callable(setter):
            setter(approval_manager)

    def set_confirmation_callback(self, callback: Any) -> None:
        """Route permission prompts through the bridge approval flow."""
        self._permission_manager.set_confirmation_callback(callback)

    def set_task_manager(self, manager: BrowserTaskManager) -> None:
        self._task_manager = manager

    def set_permission_manager(self, manager: BrowserPermissionManager) -> None:
        self._permission_manager = manager

    def set_interaction_registry(self, registry: BrowserInteractionRegistry) -> None:
        self._interaction_registry = registry

    def set_executor(self, executor: BrowserAutonomousExecutor) -> None:
        """Share the session-level executor so cancel/pause commands reach the running task."""
        self._shared_executor = executor

    def set_emit(self, emit: Any) -> None:
        self._emit = emit

    def set_llm_client(self, client: Any) -> None:
        self._llm_client = client

    def set_planner_factory(self, factory: Callable[[Any], Any]) -> None:
        self._planner_factory = factory

    def set_internal_browser_tool(self, tool: Any) -> None:
        self._internal_browser_tool = tool

    def is_mutating(self, params: dict[str, Any]) -> bool:
        return True

    async def get_confirmation(self, invocation: ToolInvocation) -> Any:
        from tools.base import ToolConfirmation
        goal = str(invocation.params.get("goal") or "browser task")
        return ToolConfirmation(
            tool_name=self.name,
            params=invocation.params,
            description=f"Run autonomous browser task: {goal}",
            affected_paths=[],
        )

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = invocation.params or {}
        try:
            parsed = BrowserAutonomousTaskInput(**params)
        except Exception as exc:
            return ToolResult.error_result(f"Invalid parameters: {exc}", metadata={"error_retryable": False})
        goal = parsed.goal

        # Ensure browser ready.
        bm = self._browser_manager
        if bm is None:
            return ToolResult.error_result("BrowserManager is not initialized.", metadata={"error_retryable": False})
        client = bm.mcp_manager.get_client(BROWSER_MCP_SERVER_NAME)
        if client is None or getattr(client, "status", None) is None or client.status.value != "connected":
            setup_res = await bm.ensure_ready(progress_callback=invocation.report_progress, require_extension=False)
            if not setup_res.ready:
                return ToolResult.error_result(setup_res.error or setup_res.message or "Failed to connect KRYTH Browser.", metadata={"error_retryable": False})
            client = bm.mcp_manager.get_client(BROWSER_MCP_SERVER_NAME)
            if client is None or client.status.value != "connected":
                return ToolResult.error_result("Browser MCP failed to connect.", metadata={"error_retryable": False})

        internal_tool = self._internal_browser_tool
        if internal_tool is None and self._browser_manager is not None:
            registry = getattr(self._browser_manager, "tool_registry", None)
            if registry is not None and hasattr(registry, "get"):
                internal_tool = registry.get("browser")
        if internal_tool is None and bm is not None:
            pass
        if internal_tool is None:
            # Last resort: reuse a tool from the config registry via session? Not available; fail closed.
            return ToolResult.error_result(
                "No browser tool with a live dispatcher is available for this session.",
                metadata={"error_retryable": False},
            )

        executor = self._shared_executor
        if executor is None:
            executor = BrowserAutonomousExecutor(
                task_manager=self._task_manager,
                permission_manager=self._permission_manager,
                interaction_registry=self._interaction_registry,
                browser_tool=internal_tool,
                approval_manager=self._approval_manager,
                max_actions=parsed.max_actions,
            )
            if self._emit is not None:
                executor.emit = self._emit
        executor.max_actions = parsed.max_actions

        # Planner
        if self._planner_factory is not None:
            planner = self._planner_factory(self._llm_client)
        else:
            if self._llm_client is None:
                from client.llm_client import LLMClient
                self._llm_client = LLMClient(self.config)
            planner = LLMBrowserPlanner(llm=self._llm_client, config=self.config)
        plan_fn = planner.make_plan_fn()

        result = await executor.run_task(goal, backend=parsed.backend, plan_fn=plan_fn)

        summary = {
            "task_id": result.task_id,
            "state": result.state,
            "success": result.success,
            "goal_achieved": result.goal_achieved,
            "actions_executed": result.actions_executed,
            "actions_failed": result.actions_failed,
            "cancelled": result.cancelled,
            "error": result.error,
            "final_url": result.final_url,
        }
        if result.success:
            return ToolResult.success_result(
                f"Autonomous browser task completed: {json.dumps(summary)}",
                metadata=summary,
                execution_status=ExecutionStatus.ACTION_EXECUTED,
                action_executed=result.actions_executed > 0,
            )
        return ToolResult.error_result(
            f"Autonomous browser task ended ({result.state}): {json.dumps(summary)}",
            metadata=summary,
            execution_status=ExecutionStatus.TASK_PARTIAL if result.actions_executed > 0 else ExecutionStatus.ACTION_FAILED,
            action_executed=result.actions_executed > 0,
        )


__all__ = ["BrowserAutonomousTaskTool", "BrowserAutonomousTaskInput"]
