"""Bounded batch execution tool for deterministic browser task plans."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, Field

from config.config import Config
from tools.base import ExecutionStatus, Tool, ToolConfirmation, ToolInvocation, ToolKind, ToolResult
from tools.browser.manager import BROWSER_MCP_SERVER_NAME, BrowserManager
from tools.browser.orchestrator import (
    BrowserOrchestrator,
    BrowserTaskPlan,
    BrowserTaskStep,
    compute_plan_hash,
)


class BrowserPlanStepInput(BaseModel):
    """Single step in a bounded browser execution plan."""

    tool_name: Literal["bsk_session", "bsk_page", "bsk_interact", "bsk_inspect"] = Field(
        ...,
        description="Browser MCP tool name.",
    )
    params: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Valid arguments for the selected bsk_* tool (must include 'action'). "
            "For bsk_interact, nest target/value/key inside inner 'params', e.g. "
            "{'action': 'fill', 'params': {'ref': '@e3', 'value': 'query'}} or "
            "{'action': 'press', 'params': {'ref': '@e3', 'key': 'Enter'}, 'sync_after': true}."
        ),
    )
    expected_url_contains: str | None = Field(
        default=None,
        description="Optional: skip this step if the active URL already contains this substring.",
    )
    expected_vom_contains: str | None = Field(
        default=None,
        description="Optional: skip this step if the current VOM already contains this text.",
    )
    sensitive: bool = Field(
        default=False,
        description="Set true for sensitive/irreversible actions (blocks batching).",
    )


class BrowserExecutePlanParams(BaseModel):
    """Parameters for executing a bounded browser task plan."""

    goal: str = Field(..., description="Short user goal for this bounded browser sequence.")
    steps: list[BrowserPlanStepInput] = Field(..., min_length=1, max_length=6)
    initial_context_id: str | None = Field(
        default=None,
        description="Optional current context_id to guard against stale plans.",
    )
    stop_when_goal_achieved: bool = Field(default=True)


class BrowserExecutePlanTool(Tool):
    """Execute a deterministic multi-step browser sequence in one round-trip."""

    name = "browser_execute_plan"
    description = (
        "Prefer this over separate `browser__bsk_*` calls whenever running 2+ "
        "predictable browser steps (e.g. search fill + Enter submit, or open + "
        "inspect). Automatically ensures browser readiness, runs low-risk steps "
        "in one turn, skips already-satisfied steps, and returns structured "
        "evidence. Never batches sensitive or HUMAN_OWNED actions."
    )
    kind = ToolKind.MCP
    schema = BrowserExecutePlanParams

    def __init__(self, config: Config, browser_manager: BrowserManager | None = None) -> None:
        super().__init__(config)
        self._browser_manager = browser_manager
        self._approval_manager: Any = None
        self._pending_plan_hashes: dict[str, str] = {}

    def set_browser_manager(self, manager: BrowserManager) -> None:
        self._browser_manager = manager

    def set_approval_manager(self, approval_manager: Any) -> None:
        self._approval_manager = approval_manager

    def is_mutating(self, params: dict[str, Any]) -> bool:
        return True

    def _build_plan(self, params: dict[str, Any]) -> BrowserTaskPlan:
        parsed = BrowserExecutePlanParams(**params)
        return BrowserTaskPlan(
            goal=parsed.goal,
            initial_context_id=parsed.initial_context_id,
            stop_when_goal_achieved=parsed.stop_when_goal_achieved,
            steps=[
                BrowserTaskStep(
                    tool_name=s.tool_name.removeprefix("browser__"),
                    params=s.params,
                    expected_url_contains=s.expected_url_contains,
                    expected_vom_contains=s.expected_vom_contains,
                    sensitive=s.sensitive,
                )
                for s in parsed.steps
            ],
        )

    async def get_confirmation(self, invocation: ToolInvocation) -> ToolConfirmation | None:
        goal = str(invocation.params.get("goal") or "browser plan")
        steps = invocation.params.get("steps") or []
        step_summary = ", ".join(
            f"{s.get('tool_name')}({(s.get('params') or {}).get('action', '')})"
            for s in steps
            if isinstance(s, dict)
        )
        try:
            plan_hash = compute_plan_hash(self._build_plan(invocation.params))
            if len(self._pending_plan_hashes) >= 64:
                self._pending_plan_hashes.pop(next(iter(self._pending_plan_hashes)))
            self._pending_plan_hashes[invocation.call_id or "_default"] = plan_hash
        except Exception:
            pass
        return ToolConfirmation(
            tool_name=self.name,
            params=invocation.params,
            description=f"Run browser plan '{goal}': [{step_summary}]",
            affected_paths=[],
        )

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        if self._browser_manager is None:
            return ToolResult.error_result("BrowserManager is not initialized for this session.")

        client = self._browser_manager.mcp_manager.get_client(BROWSER_MCP_SERVER_NAME)
        if client is None or client.status.value != "connected":
            setup_res = await self._browser_manager.ensure_ready(
                progress_callback=invocation.report_progress,
                require_extension=False,
            )
            if not setup_res.ready:
                return ToolResult.error_result(
                    setup_res.error or setup_res.message or "Failed to connect KRYTH Browser.",
                    metadata={"error_retryable": False},
                )
            client = self._browser_manager.mcp_manager.get_client(BROWSER_MCP_SERVER_NAME)
            if client is None or client.status.value != "connected":
                return ToolResult.error_result(
                    "Browser MCP failed to connect.",
                    metadata={"error_retryable": False},
                )

        orch = getattr(client, "_browser_orchestrator", None)
        if orch is None:
            orch = BrowserOrchestrator(client)
            setattr(client, "_browser_orchestrator", orch)

        plan = self._build_plan(invocation.params)
        current_plan_hash = compute_plan_hash(plan)
        approved_plan_hash = self._pending_plan_hashes.pop(invocation.call_id or "_default", None)

        # ToolRegistry.invoke binds confirmation to this exact plan hash via
        # get_confirmation(); never bypass MANUAL/PLAN modes or NEVER policy.
        from config.config import ApprovalPolicy, ExecutionMode
        exec_mode = getattr(self._approval_manager, "execution_mode", None)
        policy = getattr(self._approval_manager, "approval_policy", None)
        plan_approved = (
            self._approval_manager is not None
            and exec_mode not in {ExecutionMode.MANUAL, ExecutionMode.PLAN}
            and policy != ApprovalPolicy.NEVER
            and approved_plan_hash is not None
            and approved_plan_hash == current_plan_hash
        )

        res = await orch.execute_plan(
            plan,
            approval_manager=self._approval_manager,
            plan_approved=plan_approved,
            approved_plan_hash=approved_plan_hash,
            timeout_sec=float(getattr(self.config.browser, "connection_timeout", 30.0)),
            task_id=getattr(invocation, "task_id", None),
        )

        step_list = res.step_outputs or []
        observation_steps = sum(
            1
            for s in step_list
            if isinstance(s, dict)
            and (
                s.get("tool") == "bsk_inspect"
                or (s.get("tool") == "bsk_session" and s.get("action") in {"sync", "observe"})
            )
        )
        schema_validation_failures = 1 if res.stop_reason == "invalid_params" else 0
        permission_stops = {
            "human_owned",
            "approval_rejected",
            "approval_required",
            "sensitive_action",
            "permission_denied",
        }
        step_perm_errors = sum(
            1
            for s in step_list
            if isinstance(s, dict) and s.get("outcome") == "permission_denied"
        )
        permission_errors = step_perm_errors or (1 if res.stop_reason in permission_stops else 0)
        browser_failures = sum(
            1
            for s in step_list
            if isinstance(s, dict) and s.get("outcome") not in {"succeeded", "skipped"}
        ) + (1 if res.stop_reason == "step_exception" else 0)

        structured_summary = {
            "plan_id": res.plan_id,
            "goal": res.goal,
            "actions_planned": res.actions_planned,
            "actions_executed": res.actions_executed,
            "actions_skipped": res.actions_skipped,
            "step_outcomes": step_list,
            "final_url": res.final_url,
            "context_info": res.context_info,
            "verification_status": res.verification_status,
            "stop_reason": res.stop_reason,
            "replan_required": res.replan_required,
            "replan_reason": res.replan_reason,
            "browser_tool_ms": res.browser_tool_ms,
        }

        meta = {
            **structured_summary,
            "plan_hash": current_plan_hash,
            "planning_ms": res.planning_ms,
            "verification_ms": res.verification_ms,
            "observation_steps": observation_steps,
            "schema_validation_failures": schema_validation_failures,
            "permission_errors": permission_errors,
            "browser_failures": browser_failures,
            "error_retryable": False,
        }

        summary_json = json.dumps(structured_summary, ensure_ascii=False)
        if not res.success:
            return ToolResult.error_result(
                f"Browser plan paused ({res.stop_reason}: {res.replan_reason or res.error})\n"
                f"Plan state: {summary_json}\n{res.last_output}",
                metadata=meta,
                execution_status=(
                    ExecutionStatus.TASK_PARTIAL
                    if res.actions_executed > 0
                    else ExecutionStatus.ACTION_FAILED
                ),
                action_executed=res.actions_executed > 0,
            )

        return ToolResult.success_result(
            f"Browser plan completed ({res.actions_executed}/{res.actions_planned} executed, "
            f"{res.actions_skipped} skipped in {res.browser_tool_ms:.0f}ms).\n"
            f"Plan state: {summary_json}\n{res.last_output}",
            metadata=meta,
            execution_status=ExecutionStatus.ACTION_EXECUTED,
            action_executed=res.actions_executed > 0,
        )
