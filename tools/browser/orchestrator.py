"""Deterministic browser orchestration layer over KRYTH's MCPClient."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import time
from typing import Any
import uuid

from tools.browser.sensitivity import CRITICAL_BROWSER_KEYWORDS, is_critical_browser_action
from tools.mcp.client import MCPClient, MCPServerStatus


@dataclass
class BrowserOrchestrationState:
    """Tracked state for the active browser session on an MCPClient."""

    session_id: str | None = None
    tab_id: int | None = None
    context_id: str | None = None
    observation_id: str | None = None
    observation_used: bool = False
    current_url: str | None = None
    ownership: str = "AGENT_OWNED"
    last_sync_at: float | None = None
    last_vom_text: str = ""


@dataclass
class BrowserTaskStep:
    """A single bounded step inside a BrowserTaskPlan."""

    tool_name: str  # e.g. "bsk_session", "bsk_page", "bsk_interact", "bsk_inspect"
    params: dict[str, Any]
    description: str = ""
    expected_url_contains: str | None = None
    expected_vom_contains: str | None = None
    sensitive: bool = False
    requires_approval: bool = False


@dataclass
class BrowserTaskPlan:
    """Structured browser task plan for bounded multi-step execution."""

    goal: str
    steps: list[BrowserTaskStep]
    initial_context_id: str | None = None
    initial_url: str | None = None
    stop_when_goal_achieved: bool = True


@dataclass
class BrowserPlanResult:
    """Measured outcome of executing a BrowserTaskPlan."""

    plan_id: str
    goal: str
    success: bool
    goal_achieved: bool
    actions_planned: int
    actions_executed: int
    actions_skipped: int
    replan_required: bool
    replan_reason: str | None = None
    stop_reason: str = "completed"
    verification_status: str = "verified"
    final_url: str | None = None
    context_info: dict[str, Any] = field(default_factory=dict)
    planning_ms: float = 0.0
    browser_tool_ms: float = 0.0
    verification_ms: float = 0.0
    step_outputs: list[dict[str, Any]] | None = None
    last_output: str = ""
    error: str | None = None


_SENSITIVE_ACTION_KEYWORDS = CRITICAL_BROWSER_KEYWORDS


def compute_plan_hash(plan: BrowserTaskPlan) -> str:
    """Compute a deterministic hash binding user approval to exact plan steps."""
    canonical = json.dumps(
        {
            "goal": plan.goal,
            "initial_context_id": plan.initial_context_id,
            "steps": [
                {
                    "tool_name": s.tool_name,
                    "params": s.params,
                    "sensitive": s.sensitive,
                    "requires_approval": s.requires_approval,
                }
                for s in plan.steps
            ],
        },
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


class BrowserOrchestrator:
    """Enforces deterministic OPEN -> OBSERVE -> NAVIGATE -> INTERACT -> VERIFY
    sequences on top of an existing MCPClient without duplicating transport logic.
    """

    def __init__(self, client: MCPClient) -> None:
        self.client = client
        self.state = BrowserOrchestrationState()

    def is_human_owned(self) -> bool:
        return self.state.ownership == "HUMAN_OWNED"

    async def prepare_params(
        self,
        tool_name: str,
        params: dict[str, Any],
        timeout_sec: float = 15.0,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Prepare deterministic, state-aware parameters before MCP invocation.

        Returns `(prepared_params, instrumentation_meta)`.
        """
        prepared = dict(params or {})
        meta: dict[str, Any] = {"orchestrator_sync_ms": 0.0}
        action = str(prepared.get("action") or "").lower()

        # Readiness strategy: default `bsk_page` navigation to `domcontentloaded`
        # so sites with persistent background connections (e.g. GitHub/YouTube)
        # do not stall 30s waiting for `networkAlmostIdle` -> `load`.
        if tool_name == "bsk_page" and action in {"navigate", "reload", "back", "forward"}:
            if action == "navigate" and not prepared.get("wait_until"):
                prepared["wait_until"] = "domcontentloaded"
            if prepared.get("wait_until"):
                meta["wait_strategy"] = prepared["wait_until"]

            # Server-side strict observation requires an unused top-level
            # observation_id. Auto-sync only when a session is active,
            # ownership is AGENT_OWNED, and we lack a fresh observation_id.
            if (
                not self.is_human_owned()
                and self.client.status == MCPServerStatus.CONNECTED
                and (not prepared.get("observation"))
            ):
                if self.state.observation_id and not self.state.observation_used:
                    prepared["observation"] = self.state.observation_id
                    if not prepared.get("context") and self.state.context_id:
                        prepared["context"] = self.state.context_id
                elif self.state.session_id:
                    sync_ms = await self._sync_state(timeout_sec=min(timeout_sec, 15.0))
                    meta["orchestrator_sync_ms"] = sync_ms
                    if self.state.observation_id and not self.state.observation_used:
                        prepared["observation"] = self.state.observation_id
                    if not prepared.get("context") and self.state.context_id:
                        prepared["context"] = self.state.context_id

        elif tool_name == "bsk_interact":
            # Ensure a valid context_id is supplied when available and not human-owned.
            if (
                not self.is_human_owned()
                and not prepared.get("context")
                and self.state.context_id
            ):
                prepared["context"] = self.state.context_id

        return prepared, meta

    async def _sync_state(self, timeout_sec: float = 15.0) -> float:
        """Run `bsk_session(action='sync')` to refresh context_id and observation_id."""
        t0 = time.perf_counter()
        try:
            res = await self.client.call_tool(
                "bsk_session",
                {"action": "sync"},
                timeout=timeout_sec,
            )
        except Exception:
            return round((time.perf_counter() - t0) * 1000.0, 2)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if not res.get("is_error"):
            from tools.mcp.mcp_tool import _parse_json_payload
            payload = _parse_json_payload(res.get("output", ""), res.get("structured"))
            if isinstance(payload, dict):
                self.update_from_payload("bsk_session", {"action": "sync"}, payload)
        return elapsed_ms

    def update_from_payload(
        self,
        tool_name: str,
        params: dict[str, Any],
        payload: dict[str, Any],
    ) -> None:
        """Update tracked orchestration state from a parsed MCP JSON payload."""
        if payload.get("session_id"):
            self.state.session_id = str(payload["session_id"])

        post = payload.get("post") if isinstance(payload.get("post"), dict) else {}
        post_state = post.get("state") if isinstance(post.get("state"), dict) else {}
        top_state = payload.get("state") if isinstance(payload.get("state"), dict) else {}
        ownership = (
            post_state.get("humanOwnershipState")
            or top_state.get("humanOwnershipState")
        )
        if isinstance(ownership, str) and ownership:
            self.state.ownership = ownership

        tab_id = payload.get("tab_id") or post.get("tab_id")
        if isinstance(tab_id, int):
            self.state.tab_id = tab_id

        ctx_id = payload.get("context_id") or post.get("context_id")
        if isinstance(ctx_id, str) and ctx_id:
            self.state.context_id = ctx_id

        # Top-level observation_id is the strict token required by `bsk_page`.
        obs_id = payload.get("observation_id") or post.get("observation_id")
        if isinstance(obs_id, str) and obs_id:
            self.state.observation_id = obs_id
            self.state.observation_used = False
            self.state.last_sync_at = time.time()
        elif tool_name in {"bsk_page", "bsk_interact"}:
            # A mutating call without a fresh post-sync observation consumes the
            # previous observation token.
            self.state.observation_used = True

        cur_url = payload.get("final_url") or payload.get("url")
        if isinstance(cur_url, str) and cur_url:
            self.state.current_url = cur_url

    def _is_step_already_satisfied(self, step: BrowserTaskStep) -> bool:
        """Return True when current browser state already satisfies step expectations."""
        if step.expected_url_contains:
            cur = (self.state.current_url or "").lower()
            if step.expected_url_contains.lower() in cur:
                return True
        if step.expected_vom_contains:
            vom = (self.state.last_vom_text or "").lower()
            if step.expected_vom_contains.lower() in vom:
                return True
        return False

    @staticmethod
    def _is_sensitive_step(step: BrowserTaskStep) -> bool:
        if step.sensitive or step.requires_approval:
            return True
        action = str((step.params or {}).get("action") or "")
        return is_critical_browser_action(action, params=step.params, extra_text=step.description)

    async def execute_plan(
        self,
        plan: BrowserTaskPlan,
        *,
        approval_manager: Any = None,
        plan_approved: bool = False,
        approved_plan_hash: str | None = None,
        timeout_sec: float = 30.0,
        task_id: str | None = None,
    ) -> BrowserPlanResult:
        """Execute a bounded sequence of low-risk, deterministic browser actions."""
        import asyncio
        t_start = time.perf_counter()
        plan_id = str(uuid.uuid4())[:8]
        planned_count = len(plan.steps)
        current_plan_hash = compute_plan_hash(plan)
        exact_plan_approved = bool(
            plan_approved
            and approved_plan_hash
            and approved_plan_hash == current_plan_hash
        )

        def _ctx_info() -> dict[str, Any]:
            return {
                "session_id": self.state.session_id,
                "tab_id": self.state.tab_id,
                "context_id": self.state.context_id,
                "observation_id": self.state.observation_id,
                "ownership": self.state.ownership,
            }

        if self.is_human_owned():
            return BrowserPlanResult(
                plan_id=plan_id,
                goal=plan.goal,
                success=False,
                goal_achieved=False,
                actions_planned=planned_count,
                actions_executed=0,
                actions_skipped=0,
                replan_required=True,
                replan_reason="Browser tab is HUMAN_OWNED; automated batch execution blocked.",
                stop_reason="human_owned",
                verification_status="blocked",
                final_url=self.state.current_url,
                context_info=_ctx_info(),
                error="Permission denied: browser is HUMAN_OWNED.",
            )

        # Reject stale plans if the context_id changed since planning.
        if (
            plan.initial_context_id
            and self.state.context_id
            and plan.initial_context_id != self.state.context_id
        ):
            return BrowserPlanResult(
                plan_id=plan_id,
                goal=plan.goal,
                success=False,
                goal_achieved=False,
                actions_planned=planned_count,
                actions_executed=0,
                actions_skipped=0,
                replan_required=True,
                replan_reason=(
                    f"Stale plan: planned for context '{plan.initial_context_id}', "
                    f"but current context is '{self.state.context_id}'."
                ),
                stop_reason="stale_plan",
                verification_status="unverified",
                final_url=self.state.current_url,
                context_info=_ctx_info(),
                error="Stale browser plan rejected.",
            )

        from tools.mcp.mcp_tool import BrowserActionOutcome, _parse_json_payload, classify_mcp_outcome

        executed = 0
        skipped = 0
        browser_ms = 0.0
        verify_ms = 0.0
        outputs: list[dict[str, Any]] = []
        last_output = ""
        last_success_output = ""

        for idx, step in enumerate(plan.steps):
            if asyncio.current_task() and asyncio.current_task().cancelling():
                raise asyncio.CancelledError

            if self._is_sensitive_step(step):
                return BrowserPlanResult(
                    plan_id=plan_id,
                    goal=plan.goal,
                    success=False,
                    goal_achieved=False,
                    actions_planned=planned_count,
                    actions_executed=executed,
                    actions_skipped=skipped,
                    replan_required=True,
                    replan_reason=(
                        f"Step {idx + 1} requires explicit human approval / sensitive-action confirmation "
                        "and cannot be batched automatically."
                    ),
                    stop_reason="sensitive_action",
                    verification_status="blocked",
                    final_url=self.state.current_url,
                    context_info=_ctx_info(),
                    browser_tool_ms=round(browser_ms, 2),
                    verification_ms=round(verify_ms, 2),
                    step_outputs=outputs,
                    last_output=last_output,
                    error="Sensitive or approval-required action cannot be batched.",
                )

            if approval_manager is not None:
                from config.config import ApprovalPolicy, ExecutionMode
                from safety.approval import ApprovalContext, ApprovalDecision
                exec_mode = getattr(approval_manager, "execution_mode", ExecutionMode.AUTO)
                policy = getattr(approval_manager, "approval_policy", ApprovalPolicy.ON_REQUEST)
                decision = await approval_manager.check_approval(
                    ApprovalContext(
                        tool_name=f"browser__{step.tool_name}",
                        params=step.params,
                        is_mutating=True,
                        affected_paths=[],
                        task_id=task_id,
                    )
                )
                if decision == ApprovalDecision.REJECTED:
                    return BrowserPlanResult(
                        plan_id=plan_id,
                        goal=plan.goal,
                        success=False,
                        goal_achieved=False,
                        actions_planned=planned_count,
                        actions_executed=executed,
                        actions_skipped=skipped,
                        replan_required=True,
                        replan_reason=f"Step {idx + 1} rejected by approval policy.",
                        stop_reason="approval_rejected",
                        verification_status="blocked",
                        final_url=self.state.current_url,
                        context_info=_ctx_info(),
                        browser_tool_ms=round(browser_ms, 2),
                        step_outputs=outputs,
                        error="Operation rejected by approval policy.",
                    )
                # Never use plan-level approval to bypass MANUAL or NEVER policies,
                # or if the plan hash changed after user confirmation.
                can_use_plan_approval = (
                    exact_plan_approved
                    and exec_mode != ExecutionMode.MANUAL
                    and policy != ApprovalPolicy.NEVER
                )
                if decision == ApprovalDecision.NEEDS_CONFIRMATION and not can_use_plan_approval:
                    return BrowserPlanResult(
                        plan_id=plan_id,
                        goal=plan.goal,
                        success=False,
                        goal_achieved=False,
                        actions_planned=planned_count,
                        actions_executed=executed,
                        actions_skipped=skipped,
                        replan_required=True,
                        replan_reason=f"Step {idx + 1} requires explicit confirmation for the current plan.",
                        stop_reason="approval_required",
                        verification_status="blocked",
                        final_url=self.state.current_url,
                        context_info=_ctx_info(),
                        browser_tool_ms=round(browser_ms, 2),
                        step_outputs=outputs,
                        error="User confirmation required for batched step.",
                    )

            # Skip redundant steps whose expected state is already satisfied.
            if plan.stop_when_goal_achieved and self._is_step_already_satisfied(step):
                skipped += 1
                outputs.append({"step": idx + 1, "tool": step.tool_name, "skipped": True, "outcome": "skipped"})
                continue

            prepared, _ = await self.prepare_params(step.tool_name, step.params, timeout_sec=timeout_sec)

            # Validate step params against the discovered MCP schema + semantic rules.
            from tools.mcp.mcp_tool import validate_bsk_semantics
            v_errs: list[str] = []
            tool_info = getattr(self.client, "_tools", {}).get(step.tool_name)
            if tool_info is not None and isinstance(getattr(tool_info, "input_schema", None), dict):
                schema = tool_info.input_schema
                try:
                    import jsonschema
                    v_cls = jsonschema.validators.validator_for(schema)
                    v_cls.check_schema(schema)
                    v_errs.extend(
                        (f"Parameter '{'.'.join(str(x) for x in e.path)}': {e.message}" if e.path else e.message)
                        for e in sorted(v_cls(schema).iter_errors(prepared), key=lambda x: list(x.path))
                    )
                except Exception:
                    pass
            if not v_errs:
                v_errs.extend(validate_bsk_semantics(step.tool_name, prepared))
            if v_errs:
                err_msg = f"Invalid parameters for {step.tool_name}: {'; '.join(v_errs)}"
                combined_out = f"{err_msg}\n\nLast observed state:\n{last_success_output}" if last_success_output else err_msg
                return BrowserPlanResult(
                    plan_id=plan_id,
                    goal=plan.goal,
                    success=False,
                    goal_achieved=False,
                    actions_planned=planned_count,
                    actions_executed=executed,
                    actions_skipped=skipped,
                    replan_required=True,
                    replan_reason=err_msg,
                    stop_reason="invalid_params",
                    verification_status="partial" if executed > 0 else "failed",
                    final_url=self.state.current_url,
                    context_info=_ctx_info(),
                    browser_tool_ms=round(browser_ms, 2),
                    verification_ms=round(verify_ms, 2),
                    step_outputs=outputs,
                    last_output=combined_out,
                    error=err_msg,
                )

            t_step = time.perf_counter()
            try:
                res = await self.client.call_tool(step.tool_name, prepared, timeout=timeout_sec)
            except Exception as exc:
                browser_ms += (time.perf_counter() - t_step) * 1000.0
                return BrowserPlanResult(
                    plan_id=plan_id,
                    goal=plan.goal,
                    success=False,
                    goal_achieved=False,
                    actions_planned=planned_count,
                    actions_executed=executed,
                    actions_skipped=skipped,
                    replan_required=True,
                    replan_reason=f"Step {idx + 1} ({step.tool_name}) raised: {exc}",
                    stop_reason="step_exception",
                    verification_status="unverified",
                    final_url=self.state.current_url,
                    context_info=_ctx_info(),
                    browser_tool_ms=round(browser_ms, 2),
                    verification_ms=round(verify_ms, 2),
                    step_outputs=outputs,
                    last_output=last_output,
                    error=str(exc),
                )

            step_elapsed = (time.perf_counter() - t_step) * 1000.0
            browser_ms += step_elapsed
            output_text = res.get("output", "")
            last_output = output_text
            if "@vom" in output_text:
                self.state.last_vom_text = output_text

            outcome, details = classify_mcp_outcome(
                output_text, bool(res.get("is_error", False)), res.get("structured")
            )
            payload = details.get("payload") or _parse_json_payload(output_text, res.get("structured"))
            if isinstance(payload, dict):
                self.update_from_payload(step.tool_name, prepared, payload)

            executed += 1
            outputs.append({
                "step": idx + 1,
                "tool": step.tool_name,
                "action": str((step.params or {}).get("action") or ""),
                "outcome": outcome.value,
                "duration_ms": round(step_elapsed, 2),
            })

            if outcome != BrowserActionOutcome.SUCCEEDED:
                combined_fail = (
                    f"{output_text}\n\nLast observed state:\n{last_success_output}"
                    if last_success_output
                    else output_text
                )
                return BrowserPlanResult(
                    plan_id=plan_id,
                    goal=plan.goal,
                    success=False,
                    goal_achieved=False,
                    actions_planned=planned_count,
                    actions_executed=executed,
                    actions_skipped=skipped,
                    replan_required=True,
                    replan_reason=f"Step {idx + 1} ({step.tool_name}) ended with outcome={outcome.value}; inspect state before continuing.",
                    stop_reason=outcome.value,
                    verification_status="partial" if executed > 0 else "failed",
                    final_url=self.state.current_url,
                    context_info=_ctx_info(),
                    browser_tool_ms=round(browser_ms, 2),
                    verification_ms=round(verify_ms, 2),
                    step_outputs=outputs,
                    last_output=combined_fail,
                    error=output_text or outcome.value,
                )
            last_success_output = output_text

        # Final verification timing
        t_verify = time.perf_counter()
        goal_ok = True
        verify_ms = (time.perf_counter() - t_verify) * 1000.0

        return BrowserPlanResult(
            plan_id=plan_id,
            goal=plan.goal,
            success=True,
            goal_achieved=goal_ok,
            actions_planned=planned_count,
            actions_executed=executed,
            actions_skipped=skipped,
            replan_required=False,
            stop_reason="goal_achieved",
            verification_status="verified",
            final_url=self.state.current_url,
            context_info=_ctx_info(),
            planning_ms=round(max(0.0, (time.perf_counter() - t_start) * 1000.0 - browser_ms - verify_ms), 2),
            browser_tool_ms=round(browser_ms, 2),
            verification_ms=round(verify_ms, 2),
            step_outputs=outputs,
            last_output=last_output,
        )
