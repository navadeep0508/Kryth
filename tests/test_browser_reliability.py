"""Regression tests for KRYTH <-> KRYTH Browser (bsk mcp) reliability."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from config.config import Config, MCPServerConfig
from hooks.hook_system import HookSystem
from tools.base import ExecutionStatus, ToolInvocation
from tools.browser.installer import BrowserInstaller, InstalledBinary
from tools.browser.manager import (
    BROWSER_MCP_SERVER_NAME,
    BrowserManager,
    BrowserState,
)
from tools.browser.setup_tool import BrowserSetupTool
from tools.mcp.client import MCPClient, MCPServerStatus, MCPToolInfo
from tools.mcp.manager import MCPManager
from tools.mcp.mcp_tool import BrowserActionOutcome, MCPTool, classify_mcp_outcome
from tools.registry import create_default_registry
from utils.execution_record import ExecutionRecorder


# Representative v0.5.0 MCP schemas captured from `bsk mcp` `tools/list`.
BSK_SESSION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["action"],
    "properties": {
        "action": {
            "type": "string",
            "enum": [
                "browsers", "start", "open", "stop", "list",
                "request_prepare", "request_status", "request_claim",
                "request_cancel", "sync", "wait", "status",
            ],
        },
        "url": {"type": "string"},
        "context": {"type": "string"},
        "session": {"type": "string"},
        "timeout_ms": {"type": "integer", "minimum": 0},
    },
}

BSK_INTERACT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["action"],
    "properties": {
        "action": {
            "type": "string",
            "enum": [
                "click", "press", "fill", "hover", "select",
                "drag", "scroll_to", "wheel", "focus", "blur",
                "evaluate", "upload", "download",
            ],
        },
        "context": {"type": "string"},
        "session": {"type": "string"},
        "params": {"type": "object", "additionalProperties": True},
        "until_visible": {"type": "string"},
        "wait_timeout_ms": {"type": "integer", "minimum": 0},
    },
}

BSK_PAGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["action"],
    "properties": {
        "action": {"type": "string", "enum": ["goto", "reload", "back", "forward", "wait"]},
        "url": {"type": "string"},
        "timeout_ms": {"type": "integer", "minimum": 0},
    },
}

BSK_INSPECT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["action"],
    "properties": {
        "action": {"type": "string", "enum": ["summary", "dom", "links", "inputs", "screenshot"]},
        "selector": {"type": "string"},
        "timeout_ms": {"type": "integer", "minimum": 0},
    },
}


def _make_mcp_tool(tmp_path: Path, name: str, schema: dict, call_mock: AsyncMock) -> tuple[MCPTool, MCPClient]:
    cfg = Config(cwd=tmp_path)
    client = MCPClient(
        name=BROWSER_MCP_SERVER_NAME,
        config=MCPServerConfig(command="bsk", args=["mcp"]),
        cwd=tmp_path,
    )
    client.status = MCPServerStatus.CONNECTED
    client._client = MagicMock()
    client._client.call_tool = call_mock
    info = MCPToolInfo(
        name=name,
        description=f"Test {name}",
        input_schema=schema,
        server_name=BROWSER_MCP_SERVER_NAME,
    )
    return MCPTool(cfg, client, info, f"{BROWSER_MCP_SERVER_NAME}__{name}"), client


def _mcp_reply(text: str, *, is_error: bool = False, structured: dict | None = None):
    res = MagicMock()
    res.is_error = is_error
    item = MagicMock()
    item.text = text
    res.content = [item]
    res.structuredContent = structured
    return res


class TestBrowserReliabilityAudit:

    # 1. Valid MCP session arguments
    @pytest.mark.asyncio
    async def test_1_valid_mcp_session_arguments(self, tmp_path):
        call_mock = AsyncMock(return_value=_mcp_reply('{"session_id":"s1","context_id":"c1"}'))
        tool, _ = _make_mcp_tool(tmp_path, "bsk_session", BSK_SESSION_SCHEMA, call_mock)
        cfg = Config(cwd=tmp_path)
        reg = create_default_registry(cfg)
        reg.register_mcp_tool(tool)

        res = await reg.invoke(
            "browser__bsk_session",
            {"action": "open", "url": "https://www.youtube.com"},
            tmp_path,
            HookSystem(cfg),
        )
        assert res.success
        assert res.metadata["browser_outcome"] == BrowserActionOutcome.SUCCEEDED.value
        assert res.metadata["transport_outcome"] == "ok"

    # 2. Invalid MCP arguments caught locally before invocation
    @pytest.mark.asyncio
    async def test_2_invalid_mcp_arguments_rejected_with_field_error(self, tmp_path):
        call_mock = AsyncMock()
        tool, _ = _make_mcp_tool(tmp_path, "bsk_session", BSK_SESSION_SCHEMA, call_mock)
        cfg = Config(cwd=tmp_path)
        reg = create_default_registry(cfg)
        reg.register_mcp_tool(tool)

        # Invalid enum + unknown field must fail local validation before MCP call
        res = await reg.invoke(
            "browser__bsk_session",
            {"action": "bogus_action", "colour": "red"},
            tmp_path,
            HookSystem(cfg),
        )
        assert not res.success
        assert "Invalid parameters" in (res.error or "")
        assert "action" in (res.error or "") or "colour" in (res.error or "")
        assert res.metadata["error_retryable"] is False
        call_mock.assert_not_awaited()

    # 3. Stale tool schemas prevented after browser_setup
    @pytest.mark.asyncio
    async def test_3_schemas_refresh_immediately_after_browser_setup(self, tmp_path):
        cfg = Config(cwd=tmp_path)
        reg = create_default_registry(cfg)
        mcp = MCPManager(cfg)

        before_names = {s["name"] for s in reg.get_schemas()}
        assert "browser__bsk_session" not in before_names

        discovered = [
            MCPToolInfo("bsk_session", "Session", BSK_SESSION_SCHEMA, BROWSER_MCP_SERVER_NAME),
            MCPToolInfo("bsk_interact", "Interact", BSK_INTERACT_SCHEMA, BROWSER_MCP_SERVER_NAME),
        ]

        async def fake_connect(name: str, server_cfg: MCPServerConfig) -> MCPClient:
            client = MCPClient(name=name, config=server_cfg, cwd=tmp_path)
            client.status = MCPServerStatus.CONNECTED
            client._tools = {t.name: t for t in discovered}
            mcp._clients[name] = client
            return client

        fake_bin = InstalledBinary(path=tmp_path / "bsk.exe", version="0.5.0", managed=True)
        installer = MagicMock(spec=BrowserInstaller)
        installer.ensure_installed.return_value = fake_bin
        installer.get_installed.return_value = fake_bin

        bm = BrowserManager(cfg, mcp, reg, installer=installer)
        setup_tool = reg.get("browser_setup")
        assert isinstance(setup_tool, BrowserSetupTool)
        setup_tool.set_browser_manager(bm)

        with patch.object(mcp, "connect_server", side_effect=fake_connect), \
             patch("tools.browser.manager._run_cli_sync", return_value=(0, "Extension connected", "")):
            res = await reg.invoke("browser_setup", {}, tmp_path, HookSystem(cfg))

        assert res.success
        after_schemas = {s["name"]: s for s in reg.get_schemas()}
        assert "browser__bsk_session" in after_schemas
        assert after_schemas["browser__bsk_session"]["parameters"]["additionalProperties"] is False

    # 4. Successful fill action
    @pytest.mark.asyncio
    async def test_4_successful_fill_action(self, tmp_path):
        payload = json.dumps({"action": {"result": {"actual_value": "Python tutorials", "tab_id": 1}}})
        call_mock = AsyncMock(return_value=_mcp_reply(payload))
        tool, _ = _make_mcp_tool(tmp_path, "bsk_interact", BSK_INTERACT_SCHEMA, call_mock)

        res = await tool.execute(ToolInvocation(
            params={"action": "fill", "context": "c1", "params": {"ref": "@e5", "value": "Python tutorials"}},
            cwd=tmp_path,
        ))
        assert res.success
        assert res.action_executed is True
        assert res.metadata["browser_outcome"] == BrowserActionOutcome.SUCCEEDED.value

    # 5. Action completed but response parsing failed / partial success
    def test_5_partial_success_and_unparseable_response_classification(self):
        partial_json = json.dumps({
            "action": {"result": {"actual_value": "Python tutorials", "tab_id": 42}},
            "post": {"error": {"code": "timeout", "message": "until_visible timed out"}},
        })
        outcome, details = classify_mcp_outcome(partial_json, is_error=True)
        assert outcome == BrowserActionOutcome.PARTIALLY_SUCCEEDED
        assert details["action_result"]["actual_value"] == "Python tutorials"

        unknown_outcome, _ = classify_mcp_outcome("<<<corrupt non-json>>>", is_error=True)
        assert unknown_outcome == BrowserActionOutcome.UNKNOWN

        # Key-press responses include `"code": "Enter"` (keyboard code, not an error)
        press_json = json.dumps({"code": "Enter", "key": "Enter", "modifiers": [], "tab_id": 1435655259})
        press_outcome, _ = classify_mcp_outcome(press_json, is_error=False)
        assert press_outcome == BrowserActionOutcome.SUCCEEDED

    # 6. Click timeout does not retry blindly and distinguishes timeout source
    @pytest.mark.asyncio
    async def test_6_click_timeout_not_retried_and_classified(self, tmp_path):
        call_mock = AsyncMock(side_effect=TimeoutError("mcp call timed out"))
        tool, _ = _make_mcp_tool(tmp_path, "bsk_interact", BSK_INTERACT_SCHEMA, call_mock)

        res = await tool.execute(ToolInvocation(
            params={"action": "click", "context": "c1", "params": {"ref": "@e7"}},
            cwd=tmp_path,
        ))
        assert not res.success
        assert res.metadata["browser_outcome"] == BrowserActionOutcome.TIMED_OUT.value
        assert res.metadata["timeout_source"] == "mcp_tool"
        assert res.metadata["error_retryable"] is False

    # 7. Permission denied preserves security and returns actionable error
    @pytest.mark.asyncio
    async def test_7_permission_denied_actionable_and_blocked(self, tmp_path):
        err_json = json.dumps({
            "action": {
                "error": {
                    "code": "permission_denied",
                    "message": "Tab is currently human-owned",
                    "data": {"ownership": "HUMAN_OWNED"},
                }
            }
        })
        call_mock = AsyncMock(return_value=_mcp_reply(err_json, is_error=True))
        tool, _ = _make_mcp_tool(tmp_path, "bsk_interact", BSK_INTERACT_SCHEMA, call_mock)

        res = await tool.execute(ToolInvocation(
            params={"action": "fill", "params": {"selector": "input#search", "value": "Python"}},
            cwd=tmp_path,
        ))
        assert not res.success
        assert res.execution_status == ExecutionStatus.TASK_BLOCKED
        assert res.metadata["browser_outcome"] == BrowserActionOutcome.PERMISSION_DENIED.value
        assert res.metadata["error_retryable"] is False
        assert "human-owned" in (res.error or "").lower()

    # 8. Search already completed before retry (no automatic replay of browser__* in Agent)
    @pytest.mark.asyncio
    async def test_8_agent_does_not_blindly_retry_browser_tool(self, tmp_path):
        from agent.agent import Agent
        from client.response import StreamEvent, StreamEventType, TextDelta, ToolCall

        cfg = Config(cwd=tmp_path)
        agent = Agent(cfg)
        agent.session.context_manager = MagicMock()
        agent.session.context_manager.get_messages.return_value = []
        agent.session.save_checkpoint = MagicMock()
        agent.session.inc_turn = MagicMock()
        agent.session.note_prompt = MagicMock()
        agent.session.reset_turn_usage = MagicMock()
        agent.session.hook_system.trigger_before_agent = AsyncMock()
        agent.session.hook_system.trigger_after_agent = AsyncMock()
        agent.session.chat_compactor.auto_compact = AsyncMock(return_value=None)

        call_count = 0

        async def fake_invoke(name, params, *args, **kwargs):
            nonlocal call_count
            call_count += 1
            from tools.base import ToolResult
            return ToolResult.error_result(
                "Partial success",
                metadata={"browser_outcome": "partially_succeeded"},
            )

        agent.session.tool_registry.invoke = fake_invoke

        turn = 0

        async def fake_chat(*args, **kwargs):
            nonlocal turn
            turn += 1
            if turn == 1:
                yield StreamEvent(
                    type=StreamEventType.MESSAGE_COMPLETE,
                    tool_calls=[ToolCall(call_id="tc1", name="browser__bsk_interact", arguments={"action": "fill"})],
                )
            else:
                yield StreamEvent(type=StreamEventType.TEXT_DELTA, text_delta=TextDelta(content="Checked state."))
                yield StreamEvent(type=StreamEventType.MESSAGE_COMPLETE)

        agent.session.client.chat_completion = fake_chat

        async for _ in agent.run("search python"):
            pass

        assert call_count == 1, f"Expected 1 invocation (no blind retry), got {call_count}"

    # 9. Browser disconnected during execution triggers reconnect
    @pytest.mark.asyncio
    async def test_9_disconnect_reconnects_safely(self, tmp_path):
        call_mock = AsyncMock(side_effect=[
            BrokenPipeError("pipe closed"),
            _mcp_reply('{"url":"https://www.youtube.com"}'),
        ])
        tool, client = _make_mcp_tool(tmp_path, "bsk_inspect", BSK_INSPECT_SCHEMA, call_mock)

        async def _fake_reconnect():
            client.status = MCPServerStatus.CONNECTED

        client.reconnect = AsyncMock(side_effect=_fake_reconnect)

        res = await tool.execute(ToolInvocation(params={"action": "summary"}, cwd=tmp_path))
        client.reconnect.assert_awaited_once()
        assert res.success
        assert res.metadata["reconnected"] is True
        assert res.metadata["transport_outcome"] == "reconnected_ok"

    # 10. MCP server restarted via BrowserManager.health_check
    @pytest.mark.asyncio
    async def test_10_mcp_server_restart_via_health_check(self, tmp_path):
        cfg = Config(cwd=tmp_path)
        reg = create_default_registry(cfg)
        mcp = MCPManager(cfg)
        bm = BrowserManager(cfg, mcp, reg)
        bm._installed = InstalledBinary(path=tmp_path / "bsk.exe", version="0.5.0", managed=True)

        crashed = MCPClient(BROWSER_MCP_SERVER_NAME, MCPServerConfig(command="bsk", args=["mcp"]), tmp_path)
        crashed.status = MCPServerStatus.ERROR
        mcp._clients[BROWSER_MCP_SERVER_NAME] = crashed

        async def fake_connect(name: str, server_cfg: MCPServerConfig) -> MCPClient:
            restarted = MCPClient(name=name, config=server_cfg, cwd=tmp_path)
            restarted.status = MCPServerStatus.CONNECTED
            restarted._tools = {"bsk_session": MCPToolInfo("bsk_session", "Session", BSK_SESSION_SCHEMA, name)}
            mcp._clients[name] = restarted
            return restarted

        with patch.object(mcp, "connect_server", side_effect=fake_connect):
            ok = await bm.health_check()

        assert ok is True
        assert bm.state == BrowserState.READY
        assert reg.get("browser__bsk_session") is not None

    # 11. Cancellation during a browser action propagates cleanly
    @pytest.mark.asyncio
    async def test_11_cancellation_propagates_cleanly(self, tmp_path):
        async def slow_call(*args, **kwargs):
            await asyncio.sleep(10)

        tool, _ = _make_mcp_tool(tmp_path, "bsk_page", BSK_PAGE_SCHEMA, AsyncMock(side_effect=slow_call))
        task = asyncio.create_task(
            tool.execute(ToolInvocation(params={"action": "goto", "url": "https://www.youtube.com"}, cwd=tmp_path))
        )
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    # 12. Duplicate concurrent mutating action prevention
    @pytest.mark.asyncio
    async def test_12_duplicate_concurrent_action_prevented(self, tmp_path):
        started = asyncio.Event()
        release = asyncio.Event()

        async def blocking_call(*args, **kwargs):
            started.set()
            await release.wait()
            return _mcp_reply('{"ok":true}')

        tool, _ = _make_mcp_tool(tmp_path, "bsk_interact", BSK_INTERACT_SCHEMA, AsyncMock(side_effect=blocking_call))
        inv = ToolInvocation(params={"action": "click", "params": {"ref": "@e1"}}, cwd=tmp_path)

        t1 = asyncio.create_task(tool.execute(inv))
        await started.wait()
        res2 = await tool.execute(inv)
        assert not res2.success
        assert res2.metadata["transport_outcome"] == "skipped_duplicate"

        release.set()
        res1 = await t1
        assert res1.success

    # 13. Verified navigation & secret redaction in observability metadata
    @pytest.mark.asyncio
    async def test_13_verified_navigation_and_redacted_observability(self, tmp_path):
        call_mock = AsyncMock(return_value=_mcp_reply('{"url":"https://www.youtube.com/","title":"YouTube"}'))
        tool, _ = _make_mcp_tool(tmp_path, "bsk_page", BSK_PAGE_SCHEMA, call_mock)

        res = await tool.execute(ToolInvocation(
            params={"action": "goto", "url": "https://www.youtube.com/", "api_token": "secret-123"},
            cwd=tmp_path,
        ))
        assert res.success
        assert res.metadata["validated_args"]["api_token"] == "[redacted]"
        assert res.metadata["duration_ms"] >= 0
        assert res.metadata["browser_outcome"] == "succeeded"

    # 14. Verified search results recorded in ExecutionRecorder
    @pytest.mark.asyncio
    async def test_14_verified_search_results_recorded_in_execution_record(self, tmp_path):
        payload = json.dumps({
            "url": "https://www.youtube.com/results?search_query=Python+tutorials",
            "results": ["Python Full Course"],
        })
        call_mock = AsyncMock(return_value=_mcp_reply(payload))
        tool, _ = _make_mcp_tool(tmp_path, "bsk_inspect", BSK_INSPECT_SCHEMA, call_mock)

        res = await tool.execute(ToolInvocation(params={"action": "summary"}, cwd=tmp_path))
        assert res.success

        recorder = ExecutionRecorder(tmp_path)
        recorder.start("Open YouTube and search for Python tutorials.")
        recorder.tool_started("c1", tool.name, {"action": "summary"})
        recorder.tool_completed("c1", res, duration_ms=res.metadata["duration_ms"])
        recorded_call = recorder.record["tool_calls"][0]
        assert recorded_call["browser_outcome"] == "succeeded"
        assert recorded_call["transport_outcome"] == "ok"
        assert recorded_call["retry_count"] == 0

    # 15. Semantic pre-validation: sync rejects context; until_visible rejects @eN ref
    @pytest.mark.asyncio
    async def test_15_semantic_prevalidation_blocks_sync_context_and_vom_ref_until_visible(self, tmp_path):
        call_mock = AsyncMock()
        cfg = Config(cwd=tmp_path)
        reg = create_default_registry(cfg)
        hooks = HookSystem(cfg)

        sess_tool, _ = _make_mcp_tool(tmp_path, "bsk_session", BSK_SESSION_SCHEMA, call_mock)
        interact_tool, _ = _make_mcp_tool(tmp_path, "bsk_interact", BSK_INTERACT_SCHEMA, call_mock)
        reg.register_mcp_tool(sess_tool)
        reg.register_mcp_tool(interact_tool)

        r1 = await reg.invoke("browser__bsk_session", {"action": "sync", "context": "stale"}, tmp_path, hooks)
        assert not r1.success
        assert "does not apply" in (r1.error or "")

        r2 = await reg.invoke(
            "browser__bsk_interact",
            {"action": "fill", "params": {"ref": "@e3", "value": "x"}, "until_visible": "@e4"},
            tmp_path,
            hooks,
        )
        assert not r2.success
        assert "VOM ref" in (r2.error or "")
        call_mock.assert_not_awaited()

    # 16. Duplicate navigation prevention & fast-path browser_setup reuse
    @pytest.mark.asyncio
    async def test_16_duplicate_navigation_and_fast_setup_reuse(self, tmp_path):
        nav_reply = _mcp_reply(json.dumps({
            "final_url": "https://github.com/",
            "session_id": "s1",
            "context_id": "ctx-1",
            "observation_id": "obs-1",
        }))
        call_mock = AsyncMock(return_value=nav_reply)
        page_tool, client = _make_mcp_tool(tmp_path, "bsk_page", BSK_PAGE_SCHEMA, call_mock)

        r1 = await page_tool.execute(ToolInvocation(
            params={"action": "goto", "url": "https://github.com/"},
            cwd=tmp_path,
        ))
        assert r1.success
        # Simulate navigate action to exact same URL
        client._browser_state = {
            "current_url": "https://github.com/",
            "session_id": "s1",
            "context_id": "ctx-1",
            "observation_id": "obs-1",
        }
        # Re-check with bsk_session open on the exact same URL -> reused without MCP call
        sess_tool, _ = _make_mcp_tool(tmp_path, "bsk_session", BSK_SESSION_SCHEMA, call_mock)
        sess_tool._client = client
        r2 = await sess_tool.execute(ToolInvocation(
            params={"action": "open", "url": "https://github.com"},
            cwd=tmp_path,
        ))
        assert r2.success
        assert r2.metadata["transport_outcome"] == "reused_navigation"
        assert call_mock.await_count == 1

        # Fast-path browser_setup reuse
        cfg = Config(cwd=tmp_path)
        mcp = MCPManager(cfg)
        mcp._clients["browser"] = client
        reg = create_default_registry(cfg)
        bm = BrowserManager(cfg, mcp, reg)
        bm.state = BrowserState.READY
        bm._registered_tool_names = ["browser__bsk_session"]
        bm._installed = InstalledBinary(path=tmp_path / "bsk.exe", version="0.5.0", managed=True)
        bm.ensure_ready = AsyncMock()

        setup_tool = BrowserSetupTool(cfg, bm)
        res = await setup_tool.execute(ToolInvocation(params={}, cwd=tmp_path))
        assert res.success
        assert res.metadata["reused_connection"] is True
        bm.ensure_ready.assert_not_awaited()

    # 17. Intent routing guidelines distinguish browser vs general search
    def test_17_intent_routing_guidelines_present(self):
        from prompts.tool_guidelines import get_tool_guidelines_section
        text = get_tool_guidelines_section([])
        assert "Browser Automation & Intent Routing" in text
        assert "use my browser" in text
        assert "Information Extraction" in text
