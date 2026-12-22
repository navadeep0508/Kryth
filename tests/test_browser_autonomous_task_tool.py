from __future__ import annotations

import asyncio
import json

import pytest

from config.config import Config
from tools.browser.autonomous_task_tool import BrowserAutonomousTaskTool
from tools.browser.llm_planner import LLMBrowserPlanner
from tools.browser.task_state import BrowserTaskManager
from tools.browser.webview_tool import InternalBrowserTool


def _make_tool(tmp_path):
    cfg = Config(cwd=tmp_path)
    tool = BrowserAutonomousTaskTool(cfg)
    bm = None
    # Build a fake browser manager with a connected client
    class FakeClient:
        status = type("S", (), {"value": "connected"})()
    class FakeMCP:
        def get_client(self, name):
            return FakeClient()
    class FakeBM:
        mcp_manager = FakeMCP()
        async def ensure_ready(self, progress_callback=None, require_extension=False):
            class R:
                ready = True
                error = None
                message = None
            return R()
    bm = FakeBM()
    tool.set_browser_manager(bm)
    # internal browser tool dispatch
    it = InternalBrowserTool(cfg)
    async def dispatch(action, params):
        return {"ok": True, "url": "https://example.com/done", "title": "Done", "tab_id": "tab-1"}
    it.set_dispatcher(dispatch)
    it.set_mode("agent")
    tool.set_internal_browser_tool(it)
    return tool, cfg


def test_tool_runs_with_fake_planner(tmp_path):
    async def run():
        tool, cfg = _make_tool(tmp_path)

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

        def factory(llm):
            return LLMBrowserPlanner(llm=fake_llm)

        tool.set_planner_factory(factory)
        from tools.base import ToolInvocation
        from pathlib import Path
        res = await tool.execute(ToolInvocation(params={"goal": "go home"}, cwd=Path.cwd()))
        assert res.success is True
        assert res.metadata["actions_executed"] == 1
        assert res.metadata["state"] == "completed"

    asyncio.run(run())


def test_tool_invalid_goal(tmp_path):
    async def run():
        tool, cfg = _make_tool(tmp_path)
        from tools.base import ToolInvocation
        from pathlib import Path
        # missing goal -> pydantic error -> error result
        res = await tool.execute(ToolInvocation(params={}, cwd=Path.cwd()))
        assert res.success is False

    asyncio.run(run())
