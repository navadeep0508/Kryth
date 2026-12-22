from __future__ import annotations

import asyncio
import json

import pytest

from config.config import Config
from tools.browser.llm_planner import (
    LLMBrowserPlanner,
    PlanValidationError,
    validate_plan_action,
)
from tools.browser.task_state import BrowserTask, BrowserTaskManager


def _obs():
    return {
        "url": "https://example.com/search",
        "title": "Search",
        "tab_id": "tab-1",
        "elements": [{"id": "@e1", "label": "query"}, {"id": "@e2", "label": "submit"}],
        "text": "results here",
    }


def test_validate_valid_action():
    action = validate_plan_action(
        {"step_id": "s1", "action": "fill", "target": "query box", "target_id": "@e1",
         "params": {"value": "hello"}, "risk": "low", "consequential": False,
         "verification": "input has hello"},
        _obs(),
    )
    assert action.action == "fill"
    assert action.target_id == "@e1"
    assert action.params.get("ref") == "@e1"


def test_validate_rejects_unsupported_action():
    with pytest.raises(PlanValidationError):
        validate_plan_action({"step_id": "s1", "action": "hack"}, _obs())


def test_validate_rejects_missing_step_id():
    with pytest.raises(PlanValidationError):
        validate_plan_action({"action": "navigate", "params": {"url": "https://x.com"}}, _obs())


def test_validate_rejects_ungrounded_target():
    with pytest.raises(PlanValidationError):
        validate_plan_action(
            {"step_id": "s1", "action": "click", "target_id": "@e999"}, _obs()
        )


def test_validate_rejects_missing_target_for_click():
    with pytest.raises(PlanValidationError):
        validate_plan_action({"step_id": "s1", "action": "click"}, _obs())


def test_planner_done_returns_none():
    async def fake_llm(messages):
        return json.dumps({"done": True})

    async def run():
        planner = LLMBrowserPlanner(llm=fake_llm)
        task = BrowserTaskManager().create("search hello")
        action = await planner.plan(task, _obs())
        assert action is None

    asyncio.run(run())


def test_planner_clarify_returns_clarify_action():
    async def fake_llm(messages):
        return json.dumps({"clarify": "which field?"})

    async def run():
        planner = LLMBrowserPlanner(llm=fake_llm)
        task = BrowserTaskManager().create("search hello")
        action = await planner.plan(task, _obs())
        assert action is not None
        assert action["action"] == "clarify"
        assert "which field" in action["description"]

    asyncio.run(run())


def test_planner_valid_plan():
    async def fake_llm(messages):
        return json.dumps({
            "step_id": "step-1",
            "action": "fill",
            "target": "query",
            "target_id": "@e1",
            "params": {"value": "hello"},
            "risk": "low",
            "consequential": False,
            "verification": "input contains hello",
        })

    async def run():
        planner = LLMBrowserPlanner(llm=fake_llm)
        task = BrowserTaskManager().create("search hello")
        action = await planner.plan(task, _obs())
        assert action is not None
        assert action["action"] == "fill"
        assert action["params"]["value"] == "hello"
        assert action["verify"] == "input contains hello"

    asyncio.run(run())


def test_planner_malformed_returns_none():
    async def fake_llm(messages):
        return "not json at all"

    async def run():
        planner = LLMBrowserPlanner(llm=fake_llm)
        task = BrowserTaskManager().create("search hello")
        action = await planner.plan(task, _obs())
        assert action is None

    asyncio.run(run())


def test_planner_ungrounded_returns_none():
    async def fake_llm(messages):
        return json.dumps({
            "step_id": "step-1",
            "action": "click",
            "target_id": "@e999",
            "params": {},
        })

    async def run():
        planner = LLMBrowserPlanner(llm=fake_llm)
        task = BrowserTaskManager().create("search hello")
        action = await planner.plan(task, _obs())
        assert action is None

    asyncio.run(run())


def test_planner_code_fence_parsing():
    async def fake_llm(messages):
        return "```json\n" + json.dumps({"done": True}) + "\n```"

    async def run():
        planner = LLMBrowserPlanner(llm=fake_llm)
        task = BrowserTaskManager().create("g")
        assert await planner.plan(task, _obs()) is None

    asyncio.run(run())


def test_planner_make_plan_fn():
    async def fake_llm(messages):
        return json.dumps({"done": True})

    async def run():
        planner = LLMBrowserPlanner(llm=fake_llm)
        plan_fn = planner.make_plan_fn()
        task = BrowserTaskManager().create("g")
        res = await plan_fn(task, _obs())
        assert res is None

    asyncio.run(run())


def test_planner_uses_llm_client_nonstream():
    class FakeClient:
        async def chat_completion(self, messages, tools=None, stream=True, model=None):
            from client.response import StreamEvent, StreamEventType, TextDelta
            # non-stream: yield one MESSAGE_COMPLETE with text_delta
            yield StreamEvent(
                type=StreamEventType.MESSAGE_COMPLETE,
                text_delta=TextDelta(content=json.dumps({"done": True})),
            )

    async def run():
        client = FakeClient()
        planner = LLMBrowserPlanner(llm=client)
        task = BrowserTaskManager().create("g")
        assert await planner.plan(task, _obs()) is None

    asyncio.run(run())


def test_trim_observation_bounds_text():
    from tools.browser.llm_planner import _trim_observation
    big = "x" * 5000
    out = _trim_observation({"text": big, "url": "u"})
    assert len(out["text"]) < 5000
    assert out["url"] == "u"


def test_executor_with_llm_planner_end_to_end(tmp_path):
    import asyncio
    from tools.browser.autonomous_executor import BrowserAutonomousExecutor
    from tools.browser.permission_manager import BrowserPermissionManager
    from tools.browser.interaction_request import BrowserInteractionRegistry
    from tools.browser.webview_tool import InternalBrowserTool
    from config.config import Config

    async def run():
        cfg = Config(cwd=tmp_path)
        tool = InternalBrowserTool(cfg)
        async def dispatch(action, params):
            return {"ok": True, "url": "https://example.com/done", "title": "Done", "tab_id": "tab-1"}
        tool.set_dispatcher(dispatch)
        tool.set_mode("agent")

        calls = {"n": 0}

        async def fake_llm(messages):
            calls["n"] += 1
            if calls["n"] == 1:
                return json.dumps({
                    "step_id": "nav-1",
                    "action": "navigate",
                    "target": "home",
                    "params": {"url": "https://example.com"},
                    "risk": "low",
                    "consequential": False,
                    "verification": "url contains example.com",
                })
            return json.dumps({"done": True})

        planner = LLMBrowserPlanner(llm=fake_llm)
        tm = BrowserTaskManager()
        pm = BrowserPermissionManager()
        ir = BrowserInteractionRegistry()
        ex = BrowserAutonomousExecutor(
            task_manager=tm, permission_manager=pm,
            interaction_registry=ir, browser_tool=tool,
        )
        res = await ex.run_task("go home", plan_fn=planner.make_plan_fn())
        assert res.success is True
        assert res.actions_executed == 1

    asyncio.run(run())


def test_validate_rejects_navigate_without_url():
    with pytest.raises(PlanValidationError):
        validate_plan_action({"step_id": "s1", "action": "navigate"}, _obs())


def test_validate_rejects_press_key_without_key():
    with pytest.raises(PlanValidationError):
        validate_plan_action(
            {"step_id": "s1", "action": "press_key", "target_id": "@e1"}, _obs()
        )


def test_validate_accepts_canonical_actions():
    for act in ("select_option", "press_key", "snapshot", "create_tab",
                "switch_tab", "wait_for", "verify", "evaluate", "scroll"):
        kwargs = {"step_id": "s1", "action": act, "target_id": "@e1"}
        if act == "navigate":
            kwargs["params"] = {"url": "https://x.com"}
        if act == "create_tab":
            kwargs["params"] = {"url": "https://x.com"}
            kwargs.pop("target_id", None)
        if act in ("wait_for", "verify"):
            kwargs["params"] = {"text": "x"}
        if act == "scroll":
            kwargs["params"] = {"direction": "down"}
        if act == "evaluate":
            kwargs["params"] = {"script": "1+1"}
        if act == "select_option":
            kwargs["params"] = {"value": "v"}
        if act == "press_key":
            kwargs["params"] = {"key": "Enter"}
        if act == "snapshot":
            kwargs.pop("target_id", None)
        action = validate_plan_action(kwargs, _obs())
        assert action.action == act


def test_validate_accepts_upload_file():
    action = validate_plan_action(
        {
            "step_id": "s1",
            "action": "upload_file",
            "target_id": "@e1",
            "params": {"selector": "@e1", "path": "/tmp/sample.txt"},
        },
        _obs(),
    )
    assert action.action == "upload_file"
    assert action.params.get("selector") == "@e1"
    assert action.params.get("path") == "/tmp/sample.txt"


def test_validate_rejects_upload_file_without_path():
    with pytest.raises(PlanValidationError):
        validate_plan_action(
            {
                "step_id": "s1",
                "action": "upload_file",
                "target_id": "@e1",
                "params": {"selector": "@e1"},
            },
            _obs(),
        )


def test_validate_rejects_upload_file_without_selector():
    with pytest.raises(PlanValidationError):
        validate_plan_action(
            {
                "step_id": "s1",
                "action": "upload_file",
                "params": {"path": "/tmp/sample.txt"},
            },
            _obs(),
        )


def test_validate_rejects_legacy_aliases():
    for legacy in ("select", "press", "inspect", "new_tab"):
        with pytest.raises(PlanValidationError):
            validate_plan_action({"step_id": "s1", "action": legacy}, _obs())


def test_executor_routes_upload_file_through_internal_browser_tool(tmp_path):
    import asyncio
    from tools.browser.autonomous_executor import BrowserAutonomousExecutor
    from tools.browser.permission_manager import BrowserPermissionManager
    from tools.browser.interaction_request import BrowserInteractionRegistry
    from tools.browser.webview_tool import InternalBrowserTool
    from config.config import Config

    async def run():
        cfg = Config(cwd=tmp_path)
        tool = InternalBrowserTool(cfg)

        # Create a real file so upload lifecycle validation passes.
        sample = tmp_path / "sample.txt"
        sample.write_text("hello upload")

        dispatched = []
        async def fake_dispatch(action, params):
            dispatched.append((action, params))
            assert action == "upload_file"
            assert params.get("selector") == "#file-input"
            assert params.get("path") == str(sample)
            return {"ok": True, "tab_id": "tab-1", "text": "File assigned."}
        tool.set_dispatcher(fake_dispatch)
        tool.set_mode("agent")

        calls = {"n": 0}

        async def fake_llm(messages):
            calls["n"] += 1
            if calls["n"] == 1:
                return json.dumps({
                    "step_id": "up-1",
                    "action": "upload_file",
                    "target": "file input",
                    "target_id": "@e1",
                    "params": {"selector": "#file-input", "path": str(sample)},
                    "risk": "medium",
                    "consequential": False,
                    "verification": "file input has sample.txt",
                })
            return json.dumps({"done": True})

        planner = LLMBrowserPlanner(llm=fake_llm)
        tm = BrowserTaskManager()
        pm = BrowserPermissionManager()
        # MEDIUM-risk upload_file needs confirmation; pre-approve via callback so
        # the executor can proceed without a live UI prompt in this unit test.
        async def confirm(_req):
            return True
        pm.set_confirmation_callback(confirm)
        ir = BrowserInteractionRegistry()
        ex = BrowserAutonomousExecutor(
            task_manager=tm, permission_manager=pm,
            interaction_registry=ir, browser_tool=tool,
        )
        res = await ex.run_task("upload sample.txt", plan_fn=planner.make_plan_fn())
        assert res.success is True, res.error
        assert res.actions_executed == 1
        upload_calls = [c for c in dispatched if c[0] == "upload_file"]
        assert len(upload_calls) == 1
        assert upload_calls[0] == ("upload_file", {"selector": "#file-input", "path": str(sample)})

    asyncio.run(run())
