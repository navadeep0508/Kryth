"""Regression tests for KRYTH QA Tier 0 & Tier 1 fixes (QA-001, QA-002, QA-003, QA-004, QA-006)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from agent.agent import Agent
from agent.events import AgentEventType
from client.response import StreamEvent, StreamEventType, TextDelta, TokenUsage, ToolCall
from config.config import Config
from kryth.bridge.protocol import parse_command
from kryth.bridge.server import WebSocketBridgeServer
from kryth.bridge.service import KrythService
from tools.base import ExecutionStatus, ToolConfirmation
from utils.development_supervisor import TASK_BLOCKED, DevelopmentSupervisor
from tests.test_desktop_hardening import _open_ws, _read_ws_frame, _send_ws_text


def _init_project(tmp_path):
    (tmp_path / "package.json").write_text('{"name": "qa-demo"}\n', encoding="utf-8")


@pytest.mark.asyncio
async def test_agent_run_reloads_plan_state_before_saving_checkpoint_qa001(tmp_path):
    """Agent.run must reload PlanTool disk state before save_checkpoint() overwrites it."""
    _init_project(tmp_path)
    cfg = Config(cwd=tmp_path)
    cfg.max_total_turns = 1
    cfg.max_total_tokens = 100_000

    agent = Agent(cfg)
    await agent.session.initialize()
    try:
        call_index = 0

        async def fake_completion(_messages, *, tools=None, stream=True, model=None):
            nonlocal call_index
            call_index += 1
            if call_index == 1:
                tc = ToolCall(
                    call_id="plan-add-1",
                    name="plan",
                    arguments={"action": "add", "content": "Verify persistence"},
                )
                yield StreamEvent(type=StreamEventType.TOOL_CALL_COMPLETE, tool_call=tc)
                yield StreamEvent(
                    type=StreamEventType.MESSAGE_COMPLETE,
                    usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
                    tool_calls=[tc],
                )
            else:
                yield StreamEvent(
                    type=StreamEventType.TEXT_DELTA,
                    text_delta=TextDelta(content="Added the plan step."),
                )
                yield StreamEvent(
                    type=StreamEventType.MESSAGE_COMPLETE,
                    usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
                )

        with patch.object(agent.session.client, "chat_completion", side_effect=fake_completion):
            events = [ev async for ev in agent.run("Create a plan step")]

        sup = DevelopmentSupervisor(tmp_path)
        steps = sup.state["task_checkpoint"]["steps"]
        assert any(s.get("description") == "Verify persistence" for s in steps)
        assert sup.get_task_status() == TASK_BLOCKED

        errors = [e for e in events if e.type == AgentEventType.AGENT_ERROR]
        assert any(e.data.get("details", {}).get("budget_exhausted") is True for e in errors)
        end_ev = next(e for e in events if e.type == AgentEventType.AGENT_END)
        assert end_ev.data["execution_status"] == ExecutionStatus.TASK_BLOCKED.value
    finally:
        await agent.session.mcp_manager.shutdown()


@pytest.mark.asyncio
async def test_agent_run_token_budget_exhaustion_blocks_task_qa001(tmp_path):
    """Exhausting max_total_tokens transitions cleanly to TASK_BLOCKED with budget_exhausted."""
    _init_project(tmp_path)
    cfg = Config(cwd=tmp_path)
    cfg.max_total_turns = 10
    cfg.max_total_tokens = 10

    agent = Agent(cfg)
    await agent.session.initialize()
    try:
        async def fake_completion(_messages, *, tools=None, stream=True, model=None):
            tc = ToolCall(
                call_id="read-1",
                name="list_directories",
                arguments={"path": "."},
            )
            yield StreamEvent(type=StreamEventType.TOOL_CALL_COMPLETE, tool_call=tc)
            yield StreamEvent(
                type=StreamEventType.MESSAGE_COMPLETE,
                usage=TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30),
                tool_calls=[tc],
            )

        with patch.object(agent.session.client, "chat_completion", side_effect=fake_completion):
            events = [ev async for ev in agent.run("List files then stop on budget")]

        sup = DevelopmentSupervisor(tmp_path)
        assert sup.get_task_status() == TASK_BLOCKED
        errors = [e for e in events if e.type == AgentEventType.AGENT_ERROR]
        assert any(e.data.get("details", {}).get("budget_exhausted") is True for e in errors)
        end_ev = next(e for e in events if e.type == AgentEventType.AGENT_END)
        assert end_ev.data["execution_status"] == ExecutionStatus.TASK_BLOCKED.value
    finally:
        await agent.session.mcp_manager.shutdown()


class _MultiClientFakeService:
    _seq = 0

    def __init__(self) -> None:
        self.user_inputs_cancelled = asyncio.Event()
        self.mcp_auths_cancelled = asyncio.Event()

    def _build_state_snapshot(self) -> dict:
        return {"session_id": "fake-session", "title": "fake"}

    async def handle_command(self, _cmd) -> bool:
        return True

    async def _cancel_pending_user_inputs(self, _reason: str) -> None:
        self.user_inputs_cancelled.set()

    async def _cancel_pending_mcp_auths(self, _reason: str) -> None:
        self.mcp_auths_cancelled.set()


@pytest.mark.asyncio
async def test_disconnect_cancels_user_inputs_only_when_last_client_leaves_qa003(monkeypatch, tmp_path):
    """Multi-client disconnect keeps active futures alive until the last authenticated client drops."""
    cfg = Config(cwd=tmp_path)
    server = WebSocketBridgeServer(cfg, host="127.0.0.1", port=0)
    service = _MultiClientFakeService()

    async def fake_ensure():
        return service, False

    monkeypatch.setattr(server, "_ensure_service", fake_ensure)
    port = await server.start()
    try:
        r1, w1 = await _open_ws(port)
        _send_ws_text(w1, json.dumps({"type": "authenticate", "payload": {"token": server.service_token}}))
        await w1.drain()
        await asyncio.wait_for(_read_ws_frame(r1), timeout=5)

        r2, w2 = await _open_ws(port)
        _send_ws_text(w2, json.dumps({"type": "authenticate", "payload": {"token": server.service_token}}))
        await w2.drain()
        await asyncio.wait_for(_read_ws_frame(r2), timeout=5)

        # Dropping secondary client must NOT cancel pending interactions for client 1.
        w2.close()
        await w2.wait_closed()
        await asyncio.sleep(0.1)
        assert not service.user_inputs_cancelled.is_set()
        assert not service.mcp_auths_cancelled.is_set()

        # Dropping the last client MUST cancel user inputs & MCP auths.
        w1.close()
        await w1.wait_closed()
        await asyncio.wait_for(service.user_inputs_cancelled.wait(), timeout=5)
        await asyncio.wait_for(service.mcp_auths_cancelled.wait(), timeout=5)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_session_snapshot_and_history_contract_qa002_qa004(tmp_path):
    """_build_session_snapshot exposes in_flight_tool_calls & pending_mcp_auths, and history uses items."""
    _init_project(tmp_path)
    events = []
    svc = KrythService(Config(cwd=tmp_path), emit=lambda ev: asyncio.sleep(0, result=events.append(ev)))
    with patch("client.llm_client.LLMClient.chat_completion"):
        await svc.start()
        try:
            session = svc._agent.session
            svc._agent_state = "awaiting_mcp_auth"
            svc._active_call_id = "call-live-1"
            svc._active_tool_name = "read"
            svc._call_arguments["call-live-1"] = {"path": "package.json"}
            session.pending_mcp_auth_payloads["figma"] = {
                "server_name": "figma",
                "server_url": "https://mcp.figma.com/mcp",
                "auth_type": "oauth",
                "status": "waiting_for_browser",
                "in_chat": True,
            }

            snap = svc._build_session_snapshot()
            assert snap["agent_state"] == "awaiting_mcp_auth"
            assert snap["in_flight_tool_calls"] == [
                {"call_id": "call-live-1", "name": "read", "arguments": {"path": "package.json"}}
            ]
            assert snap["pending_mcp_auths"][0]["server_name"] == "figma"

            session.context_manager.add_user_message("Hello world")
            await svc.handle_command(
                parse_command({"id": "hist-1", "type": "get_session_history", "payload": {}})
            )
            hist_res = next(e for e in events if e.request_id == "hist-1").data["data"]
            assert isinstance(hist_res["items"], list)
            assert hist_res["items"][0]["content"] == "Hello world"
        finally:
            await svc.close()


@pytest.mark.asyncio
async def test_manual_compact_context_pins_resume_and_shadow_checkpoint_qa006(tmp_path):
    """Manual compact_context uses the shared anchoring helper so task summary & git HEAD are pinned."""
    _init_project(tmp_path)
    events = []
    svc = KrythService(Config(cwd=tmp_path), emit=lambda ev: asyncio.sleep(0, result=events.append(ev)))
    with patch("client.llm_client.LLMClient.chat_completion"):
        await svc.start()
        try:
            session = svc._agent.session
            sup = session.development_supervisor
            sup.begin_task("Harden manual compaction", force=True)
            sup.add_task_step("s1", "Pin shadow git SHA")
            session.context_manager.add_user_message("Work started")
            session.context_manager.add_assistant_message("Working on it")
            session.shadow_git = SimpleNamespace(current_head=lambda: "deadbeef12345678")

            captured_task_snapshots = []

            async def fake_compact(self, cm, preservation_instructions=None, task_snapshot=None):
                captured_task_snapshots.append(task_snapshot)
                return SimpleNamespace(
                    succeeded=True,
                    previous_estimate=100,
                    new_estimate=40,
                    previous_utilization=0.5,
                    new_utilization=0.2,
                    messages_compacted=1,
                    messages_preserved=1,
                    error=None,
                )

            with patch("kryth.bridge.service.ChatCompactor.compact", new=fake_compact):
                await svc.handle_command(
                    parse_command(
                        {
                            "id": "cmp-1",
                            "type": "compact_context",
                            "payload": {"focus": "keep auth rules"},
                        }
                    )
                )

            assert len(captured_task_snapshots) == 1
            ts = captured_task_snapshots[0]
            assert ts["resume_summary"]
            assert "Pin shadow git SHA" in ts["resume_summary"]
            assert ts["shadow_git_checkpoint"] == "deadbeef12345678"
        finally:
            await svc.close()


@pytest.mark.asyncio
async def test_lsp_diagnostics_capped_at_50_lines_qa011(tmp_path):
    """ToolRegistry caps aggregated LSP diagnostics at 50 lines before appending."""
    from hooks.hook_system import HookSystem
    from safety.approval import ApprovalManager
    from config.config import ApprovalPolicy
    from tools.core.write import WriteFileTool
    from tools.registry import ToolRegistry

    cfg = Config(cwd=tmp_path)
    registry = ToolRegistry(cfg)
    registry.register(WriteFileTool(cfg))
    registry.lsp_manager = SimpleNamespace(
        get_diagnostics=lambda _path: [f"diag line {i}" for i in range(75)]
    )
    approval_mgr = ApprovalManager(ApprovalPolicy.YOLO, tmp_path)
    result = await registry.invoke(
        "write",
        {"path": "demo.txt", "content": "ok\n"},
        tmp_path,
        HookSystem(cfg),
        approval_mgr,
    )
    assert result.success
    diag_section = (result.output or "").split("LSP diagnostics (fix before finishing):\n", 1)[1]
    diag_lines = [line for line in diag_section.splitlines() if line.strip()]
    assert len(diag_lines) == 50
    assert "diag line 49" in diag_lines[-1]
    assert "diag line 50" not in (result.output or "")
