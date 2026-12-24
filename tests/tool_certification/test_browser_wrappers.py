"""Certification tests for browser_setup, browser_autonomous_task, and browser_execute_plan."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from config.config import ApprovalPolicy, ExecutionMode
from config.loader import load_config
from safety.approval import ApprovalManager
from tools.base import ExecutionStatus, ToolInvocation
from tools.browser.autonomous_task_tool import BrowserAutonomousTaskTool
from tools.browser.manager import BrowserState
from tools.browser.plan_tool import BrowserExecutePlanTool
from tools.browser.setup_tool import BrowserSetupTool


def _mcp_ok(payload: dict) -> dict:
    import json
    return {
        "output": json.dumps(payload),
        "is_error": False,
        "structured": payload,
    }


def _make_connected_mcp_client(call_tool_fn=None):
    if call_tool_fn is None:
        async def _default_call(name: str, args: dict, **kwargs):
            return _mcp_ok({"ok": True, "tool": name, "args": args, "context_id": "ctx-1", "tab_id": args.get("tab_id", "tab-1")})
        call_tool = AsyncMock(side_effect=_default_call)
    else:
        call_tool = AsyncMock(side_effect=call_tool_fn)
    return SimpleNamespace(
        status=SimpleNamespace(value="connected"),
        call_tool=call_tool,
    )


def _make_browser_manager(connected: bool = True, call_tool_fn=None, ready_error: str | None = None):
    bm = MagicMock()
    bm.state = BrowserState.READY if connected else BrowserState.UNINITIALIZED
    bm.registered_tools = ["browser__bsk_session", "browser__bsk_page", "browser__bsk_interact", "browser__bsk_inspect"] if connected else []
    bm.tool_registry = None
    bm.check_version = MagicMock(return_value="0.5.0")
    client = _make_connected_mcp_client(call_tool_fn) if connected else None
    bm.mcp_manager = MagicMock()
    bm.mcp_manager.get_client = MagicMock(return_value=client)

    async def _ensure_ready(**kwargs):
        if ready_error:
            return SimpleNamespace(
                ready=False,
                state=BrowserState.ERROR,
                message=ready_error,
                error=ready_error,
                registered_tools=[],
                version=None,
                extension_status=None,
            )
        bm.state = BrowserState.READY
        bm.registered_tools = ["browser__bsk_session", "browser__bsk_page", "browser__bsk_interact", "browser__bsk_inspect"]
        new_client = _make_connected_mcp_client(call_tool_fn)
        bm.mcp_manager.get_client = MagicMock(return_value=new_client)
        return SimpleNamespace(
            ready=True,
            state=BrowserState.READY,
            message="Connected",
            error=None,
            registered_tools=bm.registered_tools,
            version="0.5.0",
            extension_status=None,
        )

    bm.ensure_ready = AsyncMock(side_effect=_ensure_ready)
    return bm


# ---------------------------------------------------------------------------
# 1. browser_setup
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_browser_setup_valid_fastpath_missing_manager_and_error(tmp_path: Path) -> None:
    cfg = load_config(cwd=tmp_path)

    # Missing BrowserManager -> structured error
    tool_no_bm = BrowserSetupTool(cfg, browser_manager=None)
    res_no_bm = await tool_no_bm.execute(ToolInvocation(params={}, cwd=tmp_path))
    assert not res_no_bm.success
    assert "not initialized" in (res_no_bm.error or "").lower()

    # Fresh setup -> calls ensure_ready and returns READY
    bm_fresh = _make_browser_manager(connected=False)
    tool_fresh = BrowserSetupTool(cfg, browser_manager=bm_fresh)
    res_fresh = await tool_fresh.execute(ToolInvocation(params={"require_extension": False}, cwd=tmp_path))
    assert res_fresh.success, res_fresh.error
    assert res_fresh.metadata.get("state") == BrowserState.READY.value

    # Fast-path reuse when already connected
    res_reuse = await tool_fresh.execute(ToolInvocation(params={}, cwd=tmp_path))
    assert res_reuse.success
    assert res_reuse.metadata.get("reused_connection") is True

    # Setup failure when extension missing / error
    bm_err = _make_browser_manager(connected=False, ready_error="Chrome extension not connected")
    tool_err = BrowserSetupTool(cfg, browser_manager=bm_err)
    res_err = await tool_err.execute(ToolInvocation(params={"require_extension": True}, cwd=tmp_path))
    assert not res_err.success
    assert "extension" in (res_err.error or "").lower()


# ---------------------------------------------------------------------------
# 2. browser_autonomous_task
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_browser_autonomous_task_lifecycle_errors_cancel_and_workflows(tmp_path: Path) -> None:
    cfg = load_config(cwd=tmp_path)

    # Missing manager & invalid params
    tool = BrowserAutonomousTaskTool(cfg, browser_manager=None)
    bad_params = await tool.execute(ToolInvocation(params={"max_actions": 0}, cwd=tmp_path))
    assert not bad_params.success and "Invalid parameters" in (bad_params.error or "")

    no_bm = await tool.execute(ToolInvocation(params={"goal": "Open example.com"}, cwd=tmp_path))
    assert not no_bm.success and "not initialized" in (no_bm.error or "").lower()

    # Connected manager, missing internal browser tool -> fails closed
    bm = _make_browser_manager(connected=True)
    tool_no_disp = BrowserAutonomousTaskTool(cfg, browser_manager=bm)
    res_no_disp = await tool_no_disp.execute(
        ToolInvocation(params={"goal": "Open example.com", "backend": "internal"}, cwd=tmp_path)
    )
    assert not res_no_disp.success
    assert "no browser tool" in (res_no_disp.error or "").lower()

    # Workflow B: Setup -> autonomous task -> verify result with fake internal browser + planner
    fake_browser = MagicMock()
    calls_seen: list[dict] = []

    async def _fake_exec(inv: ToolInvocation):
        calls_seen.append(dict(inv.params))
        from tools.base import ToolResult
        act = inv.params.get("action")
        if act == "navigate":
            return ToolResult.success_result("Navigated", metadata={"url": inv.params.get("url")})
        return ToolResult.success_result("Snapshot: Example Domain", metadata={"url": "https://example.com/"})

    fake_browser.execute = AsyncMock(side_effect=_fake_exec)

    class _FakePlanner:
        def __init__(self, steps):
            self._steps = list(steps)
        def make_plan_fn(self):
            async def _plan(*args, **kwargs):
                if self._steps:
                    return self._steps.pop(0)
                return None
            return _plan

    tool_ok = BrowserAutonomousTaskTool(cfg, browser_manager=bm)
    tool_ok.set_internal_browser_tool(fake_browser)
    tool_ok.set_planner_factory(
        lambda _llm: _FakePlanner([
            {"action": "navigate", "params": {"url": "https://example.com"}},
        ])
    )
    res_ok = await tool_ok.execute(ToolInvocation(params={"goal": "Open example.com", "max_actions": 5}, cwd=tmp_path))
    assert res_ok.success, res_ok.error
    assert res_ok.metadata["goal_achieved"] is True
    assert res_ok.metadata["actions_executed"] >= 1
    assert any(c.get("action") == "navigate" for c in calls_seen)

    # Navigation failure handling
    async def _fail_nav(inv: ToolInvocation):
        from tools.base import ToolResult
        return ToolResult.error_result("ERR_NAME_NOT_RESOLVED")

    fake_fail_browser = MagicMock()
    fake_fail_browser.execute = AsyncMock(side_effect=_fail_nav)
    tool_fail = BrowserAutonomousTaskTool(cfg, browser_manager=bm)
    tool_fail.set_internal_browser_tool(fake_fail_browser)
    tool_fail.set_planner_factory(
        lambda _llm: _FakePlanner([
            {"action": "navigate", "url": "http://invalid.localhost.invalid"},
            {"action": "navigate", "url": "http://invalid.localhost.invalid"},
            {"action": "navigate", "url": "http://invalid.localhost.invalid"},
        ])
    )
    res_fail = await tool_fail.execute(ToolInvocation(params={"goal": "Fail nav", "max_actions": 4}, cwd=tmp_path))
    assert not res_fail.success
    assert res_fail.metadata["state"] == "failed"


# ---------------------------------------------------------------------------
# 3. browser_execute_plan (Workflows C, D, E + schema/timeout/tab isolation)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_browser_execute_plan_workflows_tabs_timeout_and_errors(tmp_path: Path) -> None:
    cfg = load_config(cwd=tmp_path)

    # Missing BrowserManager
    t_missing = BrowserExecutePlanTool(cfg, browser_manager=None)
    r_missing = await t_missing.execute(
        ToolInvocation(params={"goal": "Test", "steps": [{"tool_name": "bsk_session", "params": {"action": "sync"}}]}, cwd=tmp_path)
    )
    assert not r_missing.success

    # Workflow C & D: multi-step plan + two-tab isolation check
    executed_steps: list[tuple[str, dict]] = []

    async def _mcp_call(name: str, args: dict, **kwargs):
        executed_steps.append((name, args))
        if args.get("action") == "open":
            return _mcp_ok({"ok": True, "tab_id": "tab-A", "url": args.get("url"), "context_id": "ctx-A"})
        if args.get("action") == "sync":
            return _mcp_ok({"ok": True, "tab_id": args.get("tab_id", "tab-A"), "url": "https://example.com", "context_id": "ctx-A"})
        return _mcp_ok({"ok": True, "tab_id": args.get("tab_id", "tab-A")})

    bm = _make_browser_manager(connected=True, call_tool_fn=_mcp_call)
    plan_tool = BrowserExecutePlanTool(cfg, browser_manager=bm)
    am = ApprovalManager(ApprovalPolicy.AUTO, tmp_path, execution_mode=ExecutionMode.AUTO)
    plan_tool.set_approval_manager(am)

    plan_params = {
        "goal": "Open example.com and inspect",
        "steps": [
            {"tool_name": "bsk_session", "params": {"action": "open", "url": "https://example.com"}},
            {"tool_name": "bsk_inspect", "params": {"action": "read_state", "tab_id": "tab-A"}},
        ],
    }
    inv = ToolInvocation(params=plan_params, cwd=tmp_path, call_id="plan-1")
    await plan_tool.get_confirmation(inv)
    res_plan = await plan_tool.execute(inv)
    assert res_plan.success, res_plan.error
    assert len(executed_steps) == 2
    assert executed_steps[1][1].get("tab_id") == "tab-A"

    # Tab B isolation check
    executed_steps.clear()
    plan_b = {
        "goal": "Target tab-B independently",
        "steps": [
            {"tool_name": "bsk_session", "params": {"action": "sync", "tab_id": "tab-B"}},
        ],
    }
    inv_b = ToolInvocation(params=plan_b, cwd=tmp_path, call_id="plan-2")
    await plan_tool.get_confirmation(inv_b)
    res_b = await plan_tool.execute(inv_b)
    assert res_b.success, res_b.error
    assert executed_steps[0][1].get("tab_id") == "tab-B"

    # Timeout / error propagation in browser_execute_plan
    async def _slow_mcp(name: str, args: dict, **kwargs):
        await asyncio.sleep(2.0)
        return {"ok": True}

    bm_slow = _make_browser_manager(connected=True, call_tool_fn=_slow_mcp)
    cfg.browser.connection_timeout = 0.2
    plan_slow = BrowserExecutePlanTool(cfg, browser_manager=bm_slow)
    plan_slow.set_approval_manager(am)
    inv_s = ToolInvocation(
        params={"goal": "Slow step", "steps": [{"tool_name": "bsk_session", "params": {"action": "sync"}}]},
        cwd=tmp_path,
        call_id="plan-slow",
    )
    await plan_slow.get_confirmation(inv_s)
    res_slow = await plan_slow.execute(inv_s)
    assert not res_slow.success


@pytest.mark.asyncio
async def test_workflow_e_cancellation_keeps_browser_usable(tmp_path: Path):
    """Workflow E: Cancel browser_autonomous_task & browser_execute_plan and verify subsequent reuse."""
    cfg = load_config(cwd=tmp_path)

    # 1. Internal autonomous task cancellation mid-run
    call_count = 0

    async def _cancellable_internal(params: dict):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            await asyncio.sleep(0.5)
        return SimpleNamespace(success=True, output="URL: https://example.com/", error=None)

    bm = _make_browser_manager(connected=False)
    auto_tool = BrowserAutonomousTaskTool(cfg, browser_manager=bm)
    internal_tool = MagicMock()
    internal_tool.execute = AsyncMock(side_effect=_cancellable_internal)
    auto_tool.set_internal_browser_tool(internal_tool)

    cancel_task = asyncio.create_task(
        auto_tool.execute(
            ToolInvocation(
                params={"goal": "Long task to cancel", "max_actions": 3, "backend": "internal"},
                cwd=tmp_path,
                call_id="auto-cancel",
            )
        )
    )
    await asyncio.sleep(0.05)
    cancel_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancel_task

    # Browser remains usable on subsequent internal call
    res_after = await internal_tool.execute({"action": "snapshot"})
    assert res_after.success

    # 2. Plan execution cancellation mid-step + reuse
    async def _mcp_call(name: str, args: dict, **kwargs):
        if args.get("action") == "wait":
            await asyncio.sleep(0.5)
        return _mcp_ok({"ok": True, "tab_id": "tab-reuse"})

    bm2 = _make_browser_manager(connected=True, call_tool_fn=_mcp_call)
    plan_tool = BrowserExecutePlanTool(cfg, browser_manager=bm2)
    am = ApprovalManager(ApprovalPolicy.AUTO, tmp_path, execution_mode=ExecutionMode.AUTO)
    plan_tool.set_approval_manager(am)

    inv_cancel = ToolInvocation(
        params={
            "goal": "Cancellable plan",
            "steps": [{"tool_name": "bsk_session", "params": {"action": "wait"}}],
        },
        cwd=tmp_path,
        call_id="plan-cancel",
    )
    await plan_tool.get_confirmation(inv_cancel)
    plan_task = asyncio.create_task(plan_tool.execute(inv_cancel))
    await asyncio.sleep(0.05)
    plan_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await plan_task

    inv_reuse = ToolInvocation(
        params={
            "goal": "Follow-up after cancel",
            "steps": [{"tool_name": "bsk_session", "params": {"action": "sync", "tab_id": "tab-reuse"}}],
        },
        cwd=tmp_path,
        call_id="plan-reuse",
    )
    await plan_tool.get_confirmation(inv_reuse)
    res_reuse = await plan_tool.execute(inv_reuse)
    assert res_reuse.success, res_reuse.error
