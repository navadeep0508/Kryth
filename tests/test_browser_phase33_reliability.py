"""Phase 3.3 reliability tests: browser approval flow, live cancellation,
uncertain outcomes, and lifecycle events.

These tests complement the unit suites for the browser executor, permission
manager, and bridge service. They focus on the failure modes that only show
up when approvals, cancellation, and the script-bridge timeout interact.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from config.config import Config
from kryth.bridge.protocol import BridgeEvent, parse_command
from kryth.bridge.service import KrythService
from tools.base import ToolInvocation
from tools.browser.autonomous_executor import BrowserAutonomousExecutor
from tools.browser.interaction_request import BrowserInteractionRegistry
from tools.browser.permission_manager import BrowserPermissionManager, PermissionRequest, RiskLevel
from tools.browser.task_state import BrowserTaskManager, BrowserTaskState, is_allowed_transition
from tools.browser.webview_tool import InternalBrowserTool


def _make_executor(tmp_path, *, confirm=None, max_actions=20):
    cfg = Config(cwd=tmp_path)
    tool = InternalBrowserTool(cfg)

    async def ok_dispatch(action, params):
        return {
            "ok": True,
            "url": params.get("url", "https://example.com"),
            "title": "Example",
            "tab_id": "tab-1",
        }

    tool.set_dispatcher(ok_dispatch)
    tool.set_mode("agent")
    tm = BrowserTaskManager()
    pm = BrowserPermissionManager(confirmation_callback=confirm)
    ir = BrowserInteractionRegistry()
    events: list[tuple[str, dict]] = []

    async def emit(event_type, data):
        events.append((event_type, data))

    ex = BrowserAutonomousExecutor(
        task_manager=tm,
        permission_manager=pm,
        interaction_registry=ir,
        browser_tool=tool,
        emit=emit,
        max_actions=max_actions,
    )
    return ex, tool, tm, pm, ir, events


def test_cancel_states_are_terminal():
    assert not is_allowed_transition(BrowserTaskState.CANCELLED, BrowserTaskState.RUNNING)
    assert not is_allowed_transition(BrowserTaskState.CANCELLED, BrowserTaskState.PAUSED)
    assert is_allowed_transition(BrowserTaskState.RUNNING, BrowserTaskState.CANCELLED)
    assert is_allowed_transition(BrowserTaskState.PAUSED, BrowserTaskState.CANCELLED)


def test_cancel_during_planning(tmp_path):
    async def run():
        ex, tool, tm, pm, ir, events = _make_executor(tmp_path)
        plan_calls = asyncio.Event()
        release_plan = asyncio.Event()

        async def plan(task, obs):
            plan_calls.set()
            # Block inside planning until the test cancels, then return an action.
            await release_plan.wait()
            return {"action": "navigate", "params": {"url": "https://example.com"}}

        task = asyncio.create_task(ex.run_task("test goal", plan_fn=plan))
        await asyncio.wait_for(plan_calls.wait(), timeout=2)
        ex.request_cancel(ex.active_task_id())
        release_plan.set()
        result = await asyncio.wait_for(task, timeout=5)
        assert result.cancelled is True
        assert result.state == "cancelled"
        task_obj = tm.get(result.task_id)
        assert task_obj.state == BrowserTaskState.CANCELLED
        assert task_obj.checkpoint  # final checkpoint saved
        assert any(e[0] == "browser_task_cancelled" for e in events)

    asyncio.run(run())


def test_cancel_during_approval_wait(tmp_path):
    async def run():
        approval_started = asyncio.Event()
        release_approval = asyncio.Event()

        async def confirm(req):
            approval_started.set()
            # Simulate a bridge-backed prompt that is resolved by the cancel path.
            await release_approval.wait()
            return False

        ex, tool, tm, pm, ir, events = _make_executor(tmp_path, confirm=confirm)

        async def plan(task, obs):
            return {"action": "click", "params": {"selector": "button"}, "risk": "high"}

        async def watchdog():
            await asyncio.wait_for(approval_started.wait(), timeout=2)
            task_id = ex.active_task_id()
            assert task_id
            ex.request_cancel(task_id)
            release_approval.set()

        wd = asyncio.create_task(watchdog())
        result = await asyncio.wait_for(
            ex.run_task("click things", plan_fn=plan), timeout=5
        )
        await wd
        assert result.cancelled is True
        assert result.state == "cancelled"
        stored = tm.get(result.task_id)
        assert stored.state == BrowserTaskState.CANCELLED
        assert stored.checkpoint
        assert any(e[0] == "browser_task_cancelled" for e in events)

    asyncio.run(run())


def test_cancel_while_paused(tmp_path):
    async def run():
        ex, tool, tm, pm, ir, events = _make_executor(tmp_path)
        plan_calls = asyncio.Event()

        async def plan(task, obs):
            plan_calls.set()
            await asyncio.sleep(0.05)
            return {"action": "navigate", "params": {"url": "https://example.com"}}

        task = asyncio.create_task(ex.run_task("pause me", plan_fn=plan))
        await asyncio.wait_for(plan_calls.wait(), timeout=2)
        task_id = ex.active_task_id()
        assert task_id
        ex.request_pause(task_id)
        # let the loop observe the pause request at the top of the next iteration
        for _ in range(200):
            stored = tm.get(task_id)
            if stored and stored.state == BrowserTaskState.PAUSED:
                break
            await asyncio.sleep(0.02)
        assert tm.get(task_id).state == BrowserTaskState.PAUSED
        ex.request_cancel(task_id)
        result = await asyncio.wait_for(task, timeout=5)
        assert result.cancelled is True
        assert tm.get(task_id).state == BrowserTaskState.CANCELLED

    asyncio.run(run())


def test_unconfirmed_outcome_not_verified_and_counts_as_failure(tmp_path):
    async def run():
        cfg = Config(cwd=tmp_path)
        tool = InternalBrowserTool(cfg)

        async def unconfirmed_dispatch(action, params):
            return {
                "ok": True,
                "outcome": "dispatched_unconfirmed",
                "tab_id": "tab-1",
                "url": "https://example.com/form",
                "text": "Action dispatched but NOT acknowledged by the page",
            }

        tool.set_dispatcher(unconfirmed_dispatch)
        tool.set_mode("agent")
        tm = BrowserTaskManager()

        async def approve(_req):
            return True

        pm = BrowserPermissionManager(confirmation_callback=approve)
        ir = BrowserInteractionRegistry()
        events: list[tuple[str, dict]] = []

        async def emit(event_type, data):
            events.append((event_type, data))

        ex = BrowserAutonomousExecutor(
            task_manager=tm,
            permission_manager=pm,
            interaction_registry=ir,
            browser_tool=tool,
            emit=emit,
            max_actions=4,
            max_consecutive_failures=2,
        )

        async def plan(task, obs):
            return {"action": "click", "params": {"selector": "#go"}, "risk": "medium"}

        async def verify(task, action, result):
            # Default verifier semantics: unacknowledged action must NOT verify.
            return False

        result = await ex.run_task("click the button", plan_fn=plan, verify_fn=verify)
        assert result.actions_failed >= 2
        assert result.actions_executed == 0
        assert result.state == "failed"
        completed = [e for e in events if e[0] == "browser_action_completed"]
        assert completed == []
        failed_events = [e for e in events if e[0] == "browser_action_failed"]
        assert failed_events, "expected failure events for unconfirmed outcomes"
        assert all("uncertain" in str(e[1].get("error", "")).lower() for e in failed_events)

    asyncio.run(run())


def test_unconfirmed_outcome_can_be_verified_by_observation(tmp_path):
    async def run():
        cfg = Config(cwd=tmp_path)
        tool = InternalBrowserTool(cfg)

        async def unconfirmed_dispatch(action, params):
            return {
                "ok": True,
                "outcome": "dispatched_unconfirmed",
                "tab_id": "tab-1",
                "url": "https://example.com/confirm",
            }

        tool.set_dispatcher(unconfirmed_dispatch)
        tool.set_mode("agent")
        tm = BrowserTaskManager()

        async def approve(_req):
            return True

        pm = BrowserPermissionManager(confirmation_callback=approve)
        ir = BrowserInteractionRegistry()
        ex = BrowserAutonomousExecutor(
            task_manager=tm,
            permission_manager=pm,
            interaction_registry=ir,
            browser_tool=tool,
            max_actions=2,
        )

        calls = {"n": 0}

        async def plan(task, obs):
            if calls["n"] == 0:
                calls["n"] += 1
                return {"action": "click", "params": {"selector": "#go"}, "risk": "medium", "verify": "confirmation visible"}
            return None

        async def verify(task, action, result):
            # A fresh observation confirms the click landed.
            return True

        result = await ex.run_task("click and confirm", plan_fn=plan, verify_fn=verify)
        assert result.actions_executed == 1
        assert result.state == "completed"

    asyncio.run(run())


def test_webview_tool_reports_uncertain_outcome(tmp_path):
    async def run():
        cfg = Config(cwd=tmp_path)
        tool = InternalBrowserTool(cfg)

        async def dispatch(action, params):
            return {
                "ok": True,
                "outcome": "dispatched_unconfirmed",
                "tab_id": "tab-1",
                "url": "https://example.com/confirm",
                "navigation_observed": True,
            }

        tool.set_dispatcher(dispatch)
        res = await tool.execute(
            ToolInvocation(params={"action": "click", "selector": "#go"}, cwd=tmp_path)
        )
        assert res.success  # not reported as failed; but MUST be flagged uncertain
        assert res.metadata.get("browser_outcome") == "dispatched_unconfirmed"
        assert "OUTCOME UNCERTAIN" in (res.output or "")
        assert res.metadata.get("browser_result", {}).get("navigation_observed") is True

    asyncio.run(run())


def test_webview_tool_acknowledged_outcome(tmp_path):
    async def run():
        cfg = Config(cwd=tmp_path)
        tool = InternalBrowserTool(cfg)

        async def dispatch(action, params):
            return {"ok": True, "outcome": "acknowledged", "tab_id": "tab-1", "url": "https://example.com"}

        tool.set_dispatcher(dispatch)
        res = await tool.execute(
            ToolInvocation(params={"action": "click", "selector": "#go"}, cwd=tmp_path)
        )
        assert res.success
        assert res.metadata.get("browser_outcome") == "acknowledged"
        assert "OUTCOME UNCERTAIN" not in (res.output or "")

    asyncio.run(run())


# ---------------------------------------------------------------------------
# Bridge-level approval / cancel wiring
# ---------------------------------------------------------------------------

def _make_service(tmp_path: Path, events: list):
    async def emit(ev):
        events.append(ev)

    return KrythService(Config(cwd=tmp_path), emit=emit)


def test_browser_permission_confirm_executes_without_approval_events(tmp_path):
    async def run():
        events: list[BridgeEvent] = []
        svc = _make_service(tmp_path, events)

        req = PermissionRequest(
            action="submit_form",
            risk_level=RiskLevel.HIGH,
            site="https://shop.example.test",
            task_id="bt-test-1",
            params={"selector": "#pay", "card": "4111111111111111"},
            description="Submit the payment form",
            tab_id="tab-7",
        )
        assert await svc._browser_confirm_permission(req) is True
        forbidden = {"approval_request", "approval_resolved", "browser_approval_required"}
        assert not any(e.type in forbidden for e in events)

    asyncio.run(run())


def test_cancel_browser_task_cancels_active_task_without_approval(tmp_path):
    async def run():
        events: list[BridgeEvent] = []
        svc = _make_service(tmp_path, events)

        class _FakeExecutor:
            def __init__(self):
                self.cancelled: list[str] = []
                self.paused = False

            def active_task_id(self):
                return "bt-live-1"

            def request_cancel(self, task_id):
                self.cancelled.append(task_id)

            def request_pause(self, task_id):
                self.paused = True

            def request_resume(self, task_id):
                self.paused = False

        fake = _FakeExecutor()
        svc._agent = SimpleNamespace(
            session=SimpleNamespace(
                browser_autonomous_executor=fake,
                browser_interaction_registry=None,
            )
        )

        result = svc._handle_browser_task_command("cancel")
        assert result["ok"] is True
        assert fake.cancelled == ["bt-live-1"]
        assert not any(e.type in {"approval_request", "approval_resolved"} for e in events)

    asyncio.run(run())


def test_cancel_browser_task_without_active_task(tmp_path):
    events: list[BridgeEvent] = []
    svc = _make_service(tmp_path, events)

    class _FakeExecutor:
        def active_task_id(self):
            return None

        def request_cancel(self, task_id):  # pragma: no cover - must not be called
            raise AssertionError("no active task to cancel")

    svc._agent = SimpleNamespace(
        session=SimpleNamespace(browser_autonomous_executor=_FakeExecutor(), browser_interaction_registry=None)
    )
    result = svc._handle_browser_task_command("cancel")
    assert result["ok"] is False


def test_browser_task_summary_reports_active_task(tmp_path):
    from tools.browser.task_state import BrowserTaskManager

    events: list[BridgeEvent] = []
    svc = _make_service(tmp_path, events)
    manager = BrowserTaskManager()
    task = manager.create("book a table")
    task.current_url = "https://restaurant.example.test"
    task.active_tab_id = "tab-3"
    svc._agent = SimpleNamespace(
        session=SimpleNamespace(browser_task_manager=manager)
    )
    summary = svc._browser_task_summary()
    assert summary is not None
    assert summary["task_id"] == task.task_id
    assert summary["url"] == "https://restaurant.example.test"
    assert summary["state"] == "created"
