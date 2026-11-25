"""Tests for BrowserOrchestrator deterministic sequencing, readiness, and instrumentation."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from config.config import Config, MCPServerConfig
from tools.base import ToolInvocation
from tools.browser.orchestrator import BrowserOrchestrator
from tools.mcp.client import MCPClient, MCPServerStatus, MCPToolInfo
from tools.mcp.mcp_tool import MCPTool


def _make_client(tmp_path, call_mock: AsyncMock) -> MCPClient:
    client = MCPClient(
        name="browser",
        config=MCPServerConfig(command="bsk", args=["mcp"]),
        cwd=tmp_path,
    )
    client.status = MCPServerStatus.CONNECTED
    client._client = MagicMock()
    client._client.call_tool = call_mock
    return client


def _mcp_reply(payload: dict):
    res = MagicMock()
    res.is_error = False
    item = MagicMock()
    item.text = json.dumps(payload)
    res.content = [item]
    res.structuredContent = None
    return res


class TestBrowserOrchestrator:

    @pytest.mark.asyncio
    async def test_1_fresh_observation_propagated_to_navigate(self, tmp_path):
        call_mock = AsyncMock()
        client = _make_client(tmp_path, call_mock)
        orch = BrowserOrchestrator(client)

        orch.update_from_payload("bsk_session", {"action": "sync"}, {
            "session_id": "s1",
            "tab_id": 10,
            "context_id": "ctx-1",
            "observation_id": "obs-top-1",
        })
        prepared, meta = await orch.prepare_params(
            "bsk_page", {"action": "navigate", "url": "https://github.com"}
        )
        assert prepared["observation"] == "obs-top-1"
        assert prepared["context"] == "ctx-1"
        assert prepared["wait_until"] == "domcontentloaded"
        assert meta["wait_strategy"] == "domcontentloaded"

    @pytest.mark.asyncio
    async def test_2_auto_sync_when_observation_used_or_missing(self, tmp_path):
        sync_reply = _mcp_reply({
            "session_id": "s1",
            "context_id": "ctx-2",
            "observation_id": "obs-top-2",
        })
        call_mock = AsyncMock(return_value=sync_reply)
        client = _make_client(tmp_path, call_mock)
        orch = BrowserOrchestrator(client)
        orch.state.session_id = "s1"
        orch.state.observation_used = True

        prepared, meta = await orch.prepare_params(
            "bsk_page", {"action": "navigate", "url": "https://github.com/navadeep0508/Kryth"}
        )
        assert prepared["observation"] == "obs-top-2"
        assert prepared["context"] == "ctx-2"
        assert meta["orchestrator_sync_ms"] >= 0.0
        call_mock.assert_awaited_once()

    def test_3_invalid_context_on_sync_prevented(self, tmp_path):
        client = _make_client(tmp_path, AsyncMock())
        tool = MCPTool(
            Config(cwd=tmp_path),
            client,
            MCPToolInfo("bsk_session", "Session", {"type": "object", "required": ["action"], "properties": {"action": {"type": "string"}, "context": {"type": "string"}}}, "browser"),
            "browser__bsk_session",
        )
        errs = tool.validate_params({"action": "sync", "context": "stale"})
        assert any("does not apply" in e for e in errs)

    @pytest.mark.asyncio
    async def test_4_wait_strategy_defaults_domcontentloaded_but_preserves_explicit(self, tmp_path):
        client = _make_client(tmp_path, AsyncMock())
        orch = BrowserOrchestrator(client)

        p1, m1 = await orch.prepare_params("bsk_page", {"action": "navigate", "url": "https://example.com"})
        assert p1["wait_until"] == "domcontentloaded"
        assert m1["wait_strategy"] == "domcontentloaded"

        p2, m2 = await orch.prepare_params("bsk_page", {"action": "navigate", "url": "https://example.com", "wait_until": "networkidle"})
        assert p2["wait_until"] == "networkidle"
        assert m2["wait_strategy"] == "networkidle"

    @pytest.mark.asyncio
    async def test_5_human_owned_blocks_auto_sync_and_context_injection(self, tmp_path):
        call_mock = AsyncMock()
        client = _make_client(tmp_path, call_mock)
        orch = BrowserOrchestrator(client)
        orch.update_from_payload("bsk_session", {"action": "sync"}, {
            "session_id": "s1",
            "context_id": "ctx-human",
            "observation_id": "obs-human",
            "state": {"humanOwnershipState": "HUMAN_OWNED"},
        })
        assert orch.is_human_owned() is True

        p_nav, _ = await orch.prepare_params("bsk_page", {"action": "navigate", "url": "https://example.com"})
        assert "observation" not in p_nav
        p_int, _ = await orch.prepare_params("bsk_interact", {"action": "click", "params": {"ref": "@e1"}})
        assert "context" not in p_int
        call_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_6_and_7_deterministic_navigation_and_state_aware_interact(self, tmp_path):
        nav_reply = _mcp_reply({
            "final_url": "https://www.youtube.com/",
            "session_id": "s1",
            "context_id": "ctx-yt",
            "observation_id": "obs-yt",
        })
        interact_reply = _mcp_reply({
            "action": {"result": {"actual_value": "Python", "tab_id": 1}},
            "post": {"context_id": "ctx-yt-2", "observation_id": "obs-yt-2"},
        })
        call_mock = AsyncMock(side_effect=[nav_reply, interact_reply])
        client = _make_client(tmp_path, call_mock)

        page_tool = MCPTool(
            Config(cwd=tmp_path), client,
            MCPToolInfo("bsk_page", "Page", {"type": "object", "required": ["action"], "properties": {"action": {"type": "string"}, "url": {"type": "string"}}}, "browser"),
            "browser__bsk_page",
        )
        interact_tool = MCPTool(
            Config(cwd=tmp_path), client,
            MCPToolInfo("bsk_interact", "Interact", {"type": "object", "required": ["action"], "properties": {"action": {"type": "string"}, "context": {"type": "string"}, "params": {"type": "object"}}}, "browser"),
            "browser__bsk_interact",
        )

        r1 = await page_tool.execute(ToolInvocation(params={"action": "navigate", "url": "https://www.youtube.com"}, cwd=tmp_path))
        assert r1.success
        assert r1.metadata["wait_strategy"] == "domcontentloaded"

        r2 = await interact_tool.execute(ToolInvocation(params={"action": "fill", "params": {"ref": "@e3", "value": "Python"}}, cwd=tmp_path))
        assert r2.success
        # Orchestrator injected ctx-yt and updated to ctx-yt-2 from post-sync
        sent_interact_args = call_mock.await_args_list[1].args[1]
        assert sent_interact_args["context"] == "ctx-yt"
        assert client._browser_orchestrator.state.context_id == "ctx-yt-2"
        assert client._browser_orchestrator.state.observation_id == "obs-yt-2"

    @pytest.mark.asyncio
    async def test_8_cancellation_during_orchestrated_call(self, tmp_path):
        async def slow(*args, **kwargs):
            await asyncio.sleep(10)

        client = _make_client(tmp_path, AsyncMock(side_effect=slow))
        tool = MCPTool(
            Config(cwd=tmp_path), client,
            MCPToolInfo("bsk_page", "Page", {"type": "object", "required": ["action"], "properties": {"action": {"type": "string"}, "url": {"type": "string"}}}, "browser"),
            "browser__bsk_page",
        )
        task = asyncio.create_task(tool.execute(ToolInvocation(params={"action": "navigate", "url": "https://example.com"}, cwd=tmp_path)))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    @pytest.mark.asyncio
    async def test_9_batch_plan_executes_search_submission_and_skips_satisfied_steps(self, tmp_path):
        from tools.browser.orchestrator import BrowserTaskPlan, BrowserTaskStep

        fill_reply = _mcp_reply({
            "action": {"result": {"actual_value": "Python tutorials", "tab_id": 1}},
            "post": {"context_id": "ctx-2", "observation_id": "obs-2"},
        })
        press_reply = _mcp_reply({
            "action": {"result": {"code": "Enter", "key": "Enter", "tab_id": 1}},
            "final_url": "https://www.youtube.com/results?search_query=Python+tutorials",
            "post": {"context_id": "ctx-3", "observation_id": "obs-3"},
        })
        call_mock = AsyncMock(side_effect=[fill_reply, press_reply])
        client = _make_client(tmp_path, call_mock)
        orch = BrowserOrchestrator(client)
        orch.state.context_id = "ctx-1"

        plan = BrowserTaskPlan(
            goal="Search YouTube for Python tutorials",
            initial_context_id="ctx-1",
            steps=[
                BrowserTaskStep("bsk_interact", {"action": "fill", "params": {"ref": "@e3", "value": "Python tutorials"}}),
                BrowserTaskStep("bsk_interact", {"action": "press", "params": {"ref": "@e3", "key": "Enter"}}),
                # Redundant click & scroll once results URL is already reached -> must be skipped!
                BrowserTaskStep("bsk_interact", {"action": "click", "params": {"ref": "@e4"}}, expected_url_contains="search_query="),
                BrowserTaskStep("bsk_interact", {"action": "wheel", "params": {"delta_y": 500}}, expected_url_contains="search_query="),
            ],
        )

        res = await orch.execute_plan(plan)
        assert res.success is True
        assert res.actions_planned == 4
        assert res.actions_executed == 2
        assert res.actions_skipped == 2
        assert call_mock.await_count == 2

    @pytest.mark.asyncio
    async def test_10_stale_plan_and_sensitive_step_rejected(self, tmp_path):
        from tools.browser.orchestrator import BrowserTaskPlan, BrowserTaskStep

        call_mock = AsyncMock()
        client = _make_client(tmp_path, call_mock)
        orch = BrowserOrchestrator(client)
        orch.state.context_id = "ctx-current"

        stale_plan = BrowserTaskPlan(
            goal="Old plan",
            initial_context_id="ctx-old",
            steps=[BrowserTaskStep("bsk_interact", {"action": "click", "params": {"ref": "@e1"}})],
        )
        r_stale = await orch.execute_plan(stale_plan)
        assert not r_stale.success
        assert r_stale.replan_required is True
        assert "Stale plan" in (r_stale.replan_reason or "")

        sensitive_plan = BrowserTaskPlan(
            goal="Checkout",
            steps=[BrowserTaskStep("bsk_interact", {"action": "click", "params": {"ref": "@e9"}}, description="Complete purchase checkout", sensitive=True)],
        )
        r_sens = await orch.execute_plan(sensitive_plan)
        assert not r_sens.success
        assert r_sens.replan_required is True
        call_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_11_unexpected_page_or_ambiguous_outcome_triggers_replan(self, tmp_path):
        from tools.browser.orchestrator import BrowserTaskPlan, BrowserTaskStep

        ambiguous_reply = MagicMock()
        ambiguous_reply.is_error = True
        item = MagicMock()
        item.text = "<<<corrupt>>>"
        ambiguous_reply.content = [item]
        ambiguous_reply.structuredContent = None

        call_mock = AsyncMock(return_value=ambiguous_reply)
        client = _make_client(tmp_path, call_mock)
        orch = BrowserOrchestrator(client)

        plan = BrowserTaskPlan(
            goal="Click and continue",
            steps=[
                BrowserTaskStep("bsk_interact", {"action": "click", "params": {"ref": "@e1"}}),
                BrowserTaskStep("bsk_interact", {"action": "click", "params": {"ref": "@e2"}}),
            ],
        )
        res = await orch.execute_plan(plan)
        assert not res.success
        assert res.replan_required is True
        assert res.actions_executed == 1
        assert call_mock.await_count == 1

    @pytest.mark.asyncio
    async def test_12_approval_policy_enforced_in_batch_plan(self, tmp_path):
        from config.config import ApprovalPolicy, ExecutionMode
        from safety.approval import ApprovalManager
        from tools.browser.orchestrator import BrowserTaskPlan, BrowserTaskStep

        client = _make_client(tmp_path, AsyncMock())
        orch = BrowserOrchestrator(client)
        plan_mode_mgr = ApprovalManager(ApprovalPolicy.AUTO, tmp_path, execution_mode=ExecutionMode.PLAN)

        plan = BrowserTaskPlan(
            goal="Mutate",
            steps=[BrowserTaskStep("bsk_interact", {"action": "click", "params": {"ref": "@e1"}})],
        )
        res = await orch.execute_plan(plan, approval_manager=plan_mode_mgr)
        assert not res.success
        assert "rejected" in (res.replan_reason or "").lower()

    def test_13_execution_recorder_tracks_performance_metrics(self, tmp_path):
        from tools.base import ToolResult
        from utils.execution_record import ExecutionRecorder

        rec = ExecutionRecorder(tmp_path)
        rec.start("Search Python")
        rec.record_llm_call(1200.5)
        rec.tool_started("c1", "browser_execute_plan", {"goal": "Search"})
        rec.tool_completed(
            "c1",
            ToolResult.success_result(
                "ok",
                metadata={
                    "actions_planned": 4,
                    "actions_executed": 2,
                    "actions_skipped": 2,
                    "browser_tool_ms": 850.0,
                    "planning_ms": 1.2,
                    "verification_ms": 0.5,
                },
            ),
            duration_ms=852.0,
        )
        perf = rec.record["performance"]
        assert perf["llm_calls"] == 1
        assert perf["llm_latency_ms"] == 1200.5
        assert perf["actions_planned"] == 4
        assert perf["actions_executed"] == 2
        assert perf["actions_skipped"] == 2
        assert perf["browser_tool_ms"] == 850.0

    def test_14_browser_execute_plan_schema_has_no_dangling_refs(self, tmp_path):
        from tools.browser.plan_tool import BrowserExecutePlanTool
        from tools.registry import create_default_registry

        cfg = Config(cwd=tmp_path)
        reg = create_default_registry(cfg)
        tool = reg.get("browser_execute_plan")
        assert isinstance(tool, BrowserExecutePlanTool)

        schema = tool.to_openai_schema()
        serialized = json.dumps(schema)
        assert "$ref" not in serialized
        assert "$defs" not in serialized
        step_props = schema["parameters"]["properties"]["steps"]["items"]["properties"]
        assert "tool_name" in step_props
        assert "params" in step_props
        assert "bsk_interact" in step_props["tool_name"]["enum"]

    @pytest.mark.asyncio
    async def test_15_browser_execute_plan_tool_end_to_end_and_result_structure(self, tmp_path):
        from config.config import ApprovalPolicy, ExecutionMode
        from hooks.hook_system import HookSystem
        from safety.approval import ApprovalManager
        from tools.browser.manager import BrowserManager, BrowserSetupResult, BrowserState
        from tools.browser.plan_tool import BrowserExecutePlanTool
        from tools.mcp.manager import MCPManager
        from tools.registry import create_default_registry

        cfg = Config(cwd=tmp_path)
        reg = create_default_registry(cfg)
        mcp = MCPManager(cfg)
        bm = BrowserManager(cfg, mcp, reg)

        fill_reply = _mcp_reply({
            "action": {"result": {"actual_value": "Python tutorials", "tab_id": 1}},
            "post": {"context_id": "ctx-2", "observation_id": "obs-2"},
        })
        press_reply = _mcp_reply({
            "action": {"result": {"code": "Enter", "key": "Enter", "tab_id": 1}},
            "final_url": "https://www.youtube.com/results?search_query=Python+tutorials",
            "post": {"context_id": "ctx-3", "observation_id": "obs-3"},
        })
        client = _make_client(tmp_path, AsyncMock(side_effect=[fill_reply, press_reply]))

        async def fake_ensure_ready(**kwargs):
            mcp._clients["browser"] = client
            bm.state = BrowserState.READY
            return BrowserSetupResult(ready=True, state=BrowserState.READY, version="0.5.0")

        bm.ensure_ready = fake_ensure_ready
        plan_tool = reg.get("browser_execute_plan")
        assert isinstance(plan_tool, BrowserExecutePlanTool)
        plan_tool.set_browser_manager(bm)
        approval_mgr = ApprovalManager(
            ApprovalPolicy.AUTO, tmp_path, execution_mode=ExecutionMode.AUTO
        )
        plan_tool.set_approval_manager(approval_mgr)

        res = await reg.invoke(
            "browser_execute_plan",
            {
                "goal": "Fill and submit search",
                "steps": [
                    {"tool_name": "bsk_interact", "params": {"action": "fill", "params": {"ref": "@e3", "value": "Python tutorials"}}},
                    {"tool_name": "bsk_interact", "params": {"action": "press", "params": {"ref": "@e3", "key": "Enter"}, "sync_after": True}},
                ],
            },
            tmp_path,
            HookSystem(cfg),
            approval_mgr,
        )
        assert res.success, f"browser_execute_plan failed: {res.error}"
        for key in (
            "plan_id", "goal", "actions_planned", "actions_executed",
            "actions_skipped", "step_outcomes", "final_url", "context_info",
            "verification_status", "stop_reason", "replan_required",
        ):
            assert key in res.metadata, f"Missing result field: {key}"
        assert res.metadata["actions_executed"] == 2
        assert res.metadata["final_url"] == "https://www.youtube.com/results?search_query=Python+tutorials"
        assert res.metadata["verification_status"] == "verified"

    @pytest.mark.asyncio
    async def test_16_plan_approval_bound_to_exact_hash_and_never_bypasses_manual_or_never(self, tmp_path):
        from config.config import ApprovalPolicy, ExecutionMode
        from safety.approval import ApprovalManager
        from tools.browser.manager import BrowserManager, BrowserSetupResult, BrowserState
        from tools.browser.orchestrator import BrowserTaskPlan, BrowserTaskStep, compute_plan_hash
        from tools.browser.plan_tool import BrowserExecutePlanTool
        from tools.mcp.manager import MCPManager
        from tools.registry import create_default_registry

        cfg = Config(cwd=tmp_path)
        call_mock = AsyncMock(return_value=_mcp_reply({"ok": True}))
        client = _make_client(tmp_path, call_mock)
        mcp = MCPManager(cfg)
        mcp._clients["browser"] = client
        bm = BrowserManager(cfg, mcp, create_default_registry(cfg))
        bm.state = BrowserState.READY
        bm.ensure_ready = AsyncMock(
            return_value=BrowserSetupResult(ready=True, state=BrowserState.READY, version="0.5.0")
        )

        # A & B: Direct execute() or mutated plan after get_confirmation() cannot bypass ON_REQUEST
        on_req_mgr = ApprovalManager(ApprovalPolicy.ON_REQUEST, tmp_path, execution_mode=ExecutionMode.AUTO)
        plan_tool = BrowserExecutePlanTool(cfg, bm)
        plan_tool.set_approval_manager(on_req_mgr)

        params_a = {
            "goal": "Safe click",
            "steps": [{"tool_name": "bsk_interact", "params": {"action": "click", "params": {"ref": "@e1"}}}],
        }
        params_b = {
            "goal": "Different click",
            "steps": [{"tool_name": "bsk_interact", "params": {"action": "click", "params": {"ref": "@e99"}}}],
        }

        # Direct execute without get_confirmation
        res_direct = await plan_tool.execute(ToolInvocation(params=params_a, cwd=tmp_path, call_id="c1"))
        assert not res_direct.success
        assert res_direct.metadata["stop_reason"] == "approval_required"
        assert res_direct.metadata["permission_errors"] == 1

        # Confirm Plan A, then try executing mutated Plan B under same call_id
        await plan_tool.get_confirmation(ToolInvocation(params=params_a, cwd=tmp_path, call_id="c2"))
        res_mutated = await plan_tool.execute(ToolInvocation(params=params_b, cwd=tmp_path, call_id="c2"))
        assert not res_mutated.success
        assert res_mutated.metadata["stop_reason"] == "approval_required"
        assert call_mock.await_count == 0

        # C & D: Orchestrator rejects MANUAL and NEVER even if exact_plan_approved hash matches
        orch = BrowserOrchestrator(client)
        plan = BrowserTaskPlan(
            goal="Mutate",
            steps=[BrowserTaskStep("bsk_interact", {"action": "click", "params": {"ref": "@e1"}})],
        )
        p_hash = compute_plan_hash(plan)

        manual_mgr = ApprovalManager(ApprovalPolicy.ON_REQUEST, tmp_path, execution_mode=ExecutionMode.MANUAL)
        res_manual = await orch.execute_plan(
            plan, approval_manager=manual_mgr, plan_approved=True, approved_plan_hash=p_hash
        )
        assert not res_manual.success
        assert res_manual.stop_reason == "approval_required"

        never_mgr = ApprovalManager(ApprovalPolicy.NEVER, tmp_path, execution_mode=ExecutionMode.AUTO)
        res_never = await orch.execute_plan(
            plan, approval_manager=never_mgr, plan_approved=True, approved_plan_hash=p_hash
        )
        assert not res_never.success
        assert res_never.stop_reason == "approval_rejected"
        assert call_mock.await_count == 0

    @pytest.mark.asyncio
    async def test_17_semantic_validation_runs_inside_browser_execute_plan(self, tmp_path):
        from tools.browser.orchestrator import BrowserTaskPlan, BrowserTaskStep

        call_mock = AsyncMock()
        client = _make_client(tmp_path, call_mock)
        orch = BrowserOrchestrator(client)

        bad_sync = BrowserTaskPlan(
            goal="Bad sync",
            steps=[BrowserTaskStep("bsk_session", {"action": "sync", "context": "ctx-1"})],
        )
        res = await orch.execute_plan(bad_sync)
        assert not res.success
        assert res.stop_reason == "invalid_params"
        assert res.actions_executed == 0
        assert call_mock.await_count == 0

        bad_until = BrowserTaskPlan(
            goal="Bad until_visible",
            steps=[BrowserTaskStep("bsk_interact", {"action": "click", "params": {"ref": "@e1"}, "until_visible": "@e3"})],
        )
        res2 = await orch.execute_plan(bad_until)
        assert not res2.success
        assert res2.stop_reason == "invalid_params"
        assert call_mock.await_count == 0

    def test_18_execution_recorder_tracks_phase6_routing_and_telemetry(self, tmp_path):
        from tools.base import ToolResult
        from tools.core.error_recovery import ErrorCategory
        from utils.execution_record import ExecutionRecorder

        rec = ExecutionRecorder(tmp_path)
        rec.start("Browse task")

        rec.tool_started("c1", "browser__bsk_session", {"action": "sync"})
        rec.tool_completed(
            "c1",
            ToolResult.success_result("ok", metadata={"browser_outcome": "succeeded"}),
            duration_ms=50.0,
        )
        rec.tool_started("c2", "browser__bsk_inspect", {"action": "summary"})
        rec.tool_completed(
            "c2",
            ToolResult.success_result("ok", metadata={"browser_outcome": "succeeded"}),
            duration_ms=40.0,
        )
        rec.tool_started("c3", "browser__bsk_interact", {"action": "click"})
        rec.tool_completed(
            "c3",
            ToolResult.error_result(
                "Invalid params",
                metadata={"error_category": ErrorCategory.ARGUMENT_PARSING_ERROR.value},
            ),
            duration_ms=5.0,
        )
        perf = rec.record["performance"]
        assert perf["routing_decision"] == "single_tool"
        assert perf["plan_selected"] is False
        assert perf["observation_calls"] == 2
        assert perf["planning_calls"] == 0
        assert perf["schema_validation_failures"] == 1

        rec.tool_started("c4", "browser_execute_plan", {"goal": "Search"})
        rec.tool_completed(
            "c4",
            ToolResult.success_result(
                "done",
                metadata={
                    "actions_planned": 2,
                    "actions_executed": 2,
                    "actions_skipped": 0,
                    "observation_steps": 1,
                    "verification_status": "verified",
                    "browser_tool_ms": 400.0,
                },
            ),
            duration_ms=410.0,
        )
        rec.finalize("Completed", task_checkpoint=None)
        perf = rec.record["performance"]
        assert perf["routing_decision"] == "planner"
        assert perf["plan_selected"] is True
        assert perf["planning_calls"] == 1
        assert perf["observation_calls"] == 3
        assert perf["final_verification_status"] == "verified"

    def test_19_prompt_guidelines_enforce_two_stage_planning_and_routing(self):
        from prompts.tool_guidelines import get_tool_guidelines_section

        text = get_tool_guidelines_section([])
        assert "Stage A" in text
        assert "Stage B" in text
        assert "browser_execute_plan" in text
        assert "Do NOT fall back to `search` / `fetch`" in text
        assert "NEVER bundle `bsk_session(open)` + `bsk_interact(@eN)`" in text
        assert "NEVER `browser__bsk_plan`" in text

    def test_20_parse_doctor_output_ignores_hint_text_when_disconnected(self):
        from tools.browser.manager import ExtensionReadiness, parse_doctor_output

        stdout = (
            "ok    daemon running                   pid 14712 at ws://127.0.0.1:52800\n"
            "FAIL  extension connected              0 browsers connected — hint: if the extension is not installed, "
            "install it from https://chromewebstore.google.com\n"
        )
        status = parse_doctor_output(0, stdout, "")
        assert not status.connected
        assert status.readiness == ExtensionReadiness.BROWSER_NOT_RUNNING
        assert status.readiness != ExtensionReadiness.NOT_INSTALLED
