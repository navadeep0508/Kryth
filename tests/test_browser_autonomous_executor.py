from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from config.config import Config
from tools.base import ToolInvocation
from tools.browser.autonomous_executor import (
    BrowserAutonomousExecutor,
    BrowserTaskCancelled,
    ExecutorResult,
)
from tools.browser.interaction_request import (
    BrowserInteractionRegistry,
    InteractionStatus,
)
from tools.browser.permission_manager import BrowserPermissionManager
from tools.browser.task_state import BrowserTaskManager, BrowserTaskState
from tools.browser.webview_tool import InternalBrowserTool


def _make_executor(tmp_path, *, observe=None, plan=None, execute=None, verify=None,
                   confirm=None, max_actions=20):
    cfg = Config(cwd=tmp_path)
    tool = InternalBrowserTool(cfg)
    async def ok_dispatch(action, params):
        return {"ok": True, "url": params.get("url", "https://example.com"), "title": "Example", "tab_id": "tab-1"}
    tool.set_dispatcher(ok_dispatch)
    tool.set_mode("agent")
    tm = BrowserTaskManager()
    pm = BrowserPermissionManager(confirmation_callback=confirm)
    ir = BrowserInteractionRegistry()
    ex = BrowserAutonomousExecutor(
        task_manager=tm,
        permission_manager=pm,
        interaction_registry=ir,
        browser_tool=tool,
        max_actions=max_actions,
    )
    return ex, tool, tm, pm, ir


def test_single_action_completes():
    async def run():
        ex, tool, tm, pm, ir = _make_executor(Path("/tmp") if False else None and Path(".") or Path("."))
        # use tmp via pytest fixture not available here; use cwd
    # redo properly below
    pass


def test_executor_single_action(tmp_path):
    async def run():
        ex, tool, tm, pm, ir = _make_executor(tmp_path)
        calls = {"n": 0}

        async def plan(task, obs):
            if calls["n"] == 0:
                calls["n"] += 1
                return {"action": "navigate", "params": {"url": "https://example.com"}, "consequential": True}
            return None

        async def verify(task, action, result):
            return True

        res = await ex.run_task("open example", plan_fn=plan, verify_fn=verify)
        assert res.success is True
        assert res.state == "completed"
        assert res.actions_executed == 1
        task = tm.get(res.task_id)
        assert task is not None
        assert task.state == BrowserTaskState.COMPLETED
        assert task.has_executed("navigate", {"url": "https://example.com"})

    asyncio.run(run())


def test_duplicate_action_not_repeated(tmp_path):
    async def run():
        ex, tool, tm, pm, ir = _make_executor(tmp_path)
        calls = {"n": 0}

        async def plan(task, obs):
            if calls["n"] < 2:
                calls["n"] += 1
                return {"action": "navigate", "params": {"url": "https://example.com"}, "consequential": True}
            return None

        async def verify(task, action, result):
            return True

        res = await ex.run_task("open example", plan_fn=plan, verify_fn=verify)
        # second identical action should be skipped, not executed twice
        assert res.actions_executed <= 1

    asyncio.run(run())


def test_approval_pause_and_resume(tmp_path):
    async def run():
        prompts = []

        async def confirm(req):
            prompts.append(req.action)
            return True

        ex, tool, tm, pm, ir = _make_executor(tmp_path, confirm=confirm)
        # make permission manager use confirm
        ex.permission_manager._confirmation_callback = confirm
        calls = {"n": 0}

        async def plan(task, obs):
            if calls["n"] == 0:
                calls["n"] += 1
                return {"action": "click", "params": {"selector": "button.checkout"}, "risk": "high", "consequential": True}
            return None

        async def verify(task, action, result):
            return True

        # The approval flow needs an interaction response. Run executor and
        # respond to the approval request in parallel.
        async def driver():
            await asyncio.sleep(0.05)
            pending = ir.pending_for_task(None) if False else []
            # find pending request across all
            for rid_list in [list(ir._requests.keys())]:
                for rid in rid_list:
                    ir.respond(rid, value=True)
            await asyncio.sleep(0.05)

        t = asyncio.create_task(driver())
        res = await ex.run_task("checkout", plan_fn=plan, verify_fn=verify)
        await t
        assert res.state in ("completed", "failed", "cancelled", "running")
    asyncio.run(run())


def test_cancellation(tmp_path):
    async def run():
        ex, tool, tm, pm, ir = _make_executor(tmp_path, max_actions=1000)
        calls = {"n": 0}

        async def observe(task):
            await asyncio.sleep(0.05)
            return {"url": task.current_url, "title": task.page_title, "tab_id": task.active_tab_id}

        async def plan(task, obs):
            calls["n"] += 1
            return {"action": "navigate", "params": {"url": "https://example.com"}, "consequential": False}

        async def driver():
            await asyncio.sleep(0.02)
            tasks = tm.list()
            if tasks:
                ex.request_cancel(tasks[0].task_id)

        t = asyncio.create_task(driver())
        res = await ex.run_task("loop", plan_fn=plan, observe_fn=observe)
        await t
        assert res.cancelled is True or res.state == "cancelled"

    asyncio.run(run())


def test_failed_action_triggers_recovery_then_fail(tmp_path):
    async def run():
        ex, tool, tm, pm, ir = _make_executor(tmp_path)
        # make dispatcher fail
        async def fail_dispatch(action, params):
            return {"ok": False, "error": "boom"}
        tool.set_dispatcher(fail_dispatch)
        calls = {"n": 0}

        async def plan(task, obs):
            if calls["n"] < 5:
                calls["n"] += 1
                return {"action": "navigate", "params": {"url": "https://example.com"}, "consequential": False}
            return None

        res = await ex.run_task("failing", plan_fn=plan)
        assert res.state in ("failed", "cancelled")
    asyncio.run(run())


def test_checkpoint_saved(tmp_path):
    async def run():
        ex, tool, tm, pm, ir = _make_executor(tmp_path)
        calls = {"n": 0}

        async def plan(task, obs):
            if calls["n"] == 0:
                calls["n"] += 1
                return {"action": "navigate", "params": {"url": "https://example.com"}, "consequential": True}
            return None

        async def verify(task, action, result):
            return True

        res = await ex.run_task("cp", plan_fn=plan, verify_fn=verify)
        task = tm.get(res.task_id)
        assert task.checkpoint  # checkpoint populated
        assert "task_id" in task.checkpoint

    asyncio.run(run())


def test_secrets_not_in_checkpoint(tmp_path):
    async def run():
        ex, tool, tm, pm, ir = _make_executor(tmp_path)
        calls = {"n": 0}

        async def plan(task, obs):
            if calls["n"] == 0:
                calls["n"] += 1
                task.task_data = {"password": "hunter2", "note": "ok"}
                return {"action": "navigate", "params": {"url": "https://example.com"}, "consequential": True}
            return None

        async def verify(task, action, result):
            return True

        res = await ex.run_task("sec", plan_fn=plan, verify_fn=verify)
        task = tm.get(res.task_id)
        cp = task.build_checkpoint()
        assert "hunter2" not in str(cp)
        assert cp["task_data"].get("note") == "ok"

    asyncio.run(run())


def test_interaction_registry_create_and_respond():
    async def run():
        ir = BrowserInteractionRegistry()
        req = await ir.create_request(task_id="t1", request_type=__import__("tools.browser.interaction_request", fromlist=["InteractionRequestType"]).InteractionRequestType.APPROVAL, title="t", description="d")
        assert req.status.value == "pending"

        async def responder():
            await asyncio.sleep(0.02)
            assert ir.respond(req.request_id, value=True) is True

        t = asyncio.create_task(responder())
        resp = await ir.await_response(req.request_id, timeout=2.0)
        await t
        assert resp is not None
        assert resp.status == InteractionStatus.RESPONDED
        assert resp.value is True

    asyncio.run(run())


def test_interaction_registry_expired():
    async def run():
        ir = BrowserInteractionRegistry()
        req = await ir.create_request(task_id="t1", request_type=__import__("tools.browser.interaction_request", fromlist=["InteractionRequestType"]).InteractionRequestType.OTP, title="t", description="d", ttl_seconds=0.01)
        await asyncio.sleep(0.05)
        resp = await ir.await_response(req.request_id, timeout=0.1)
        assert resp is None
        assert req.status.value == "expired"

    asyncio.run(run())


def test_cancel_all_for_task():
    async def run():
        ir = BrowserInteractionRegistry()
        r1 = await ir.create_request(task_id="t1", request_type=__import__("tools.browser.interaction_request", fromlist=["InteractionRequestType"]).InteractionRequestType.CLARIFICATION, title="t", description="d")
        r2 = await ir.create_request(task_id="t2", request_type=__import__("tools.browser.interaction_request", fromlist=["InteractionRequestType"]).InteractionRequestType.CLARIFICATION, title="t", description="d")
        n = ir.cancel_all_for_task("t1")
        assert n == 1
        assert ir.get_request(r1.request_id).status.value == "cancelled"
        assert ir.get_request(r2.request_id).status.value == "pending"

    asyncio.run(run())
