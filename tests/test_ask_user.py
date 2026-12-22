"""Tests for interactive `ask_user` tool, mid-loop suspension, MCP elicitation, and cancellation."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agent.agent import Agent
from client.response import StreamEvent, StreamEventType, TextDelta, TokenUsage, ToolCall
from config.config import ApprovalPolicy, Config, ExecutionMode, MCPServerConfig
from hooks.hook_system import HookSystem
from kryth.bridge.protocol import BridgeEvent, CommandRequest
from kryth.bridge.service import KrythService
from prompts.system import get_system_prompt
from safety.approval import ApprovalManager
from tools.base import ToolKind
from tools.mcp.client import MCPClient
from tools.registry import create_default_registry


class _FakeAskLLMClient:
    """Two-turn mock LLM that calls `ask_user` on pass 1 and consumes its answer on pass 2."""

    def __init__(self, tool_args: dict[str, Any]) -> None:
        self.tool_args = tool_args
        self.recorded_messages: list[list[dict[str, Any]]] = []
        self._turn = 0

    async def chat_completion(self, messages, tools=None, stream=True):
        del tools, stream
        self.recorded_messages.append([dict(m) for m in messages])
        self._turn += 1
        if self._turn == 1:
            yield StreamEvent(
                type=StreamEventType.TOOL_CALL_COMPLETE,
                tool_call=ToolCall(
                    call_id="call-ask-1",
                    name="ask_user",
                    arguments=dict(self.tool_args),
                ),
            )
            yield StreamEvent(
                type=StreamEventType.MESSAGE_COMPLETE,
                usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            )
            return

        # Verify tool answer arrived before emitting final response
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        reply = f"Proceeding with: {tool_msgs[-1].get('content', '')}" if tool_msgs else "Done."
        yield StreamEvent(type=StreamEventType.TEXT_DELTA, text_delta=TextDelta(content=reply))
        yield StreamEvent(
            type=StreamEventType.MESSAGE_COMPLETE,
            usage=TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30),
        )

    async def close(self) -> None:
        return None


def test_ask_user_tool_registered_and_prompt_guidance(tmp_path: Path) -> None:
    cfg = Config(cwd=tmp_path)
    registry = create_default_registry(cfg)
    tool = registry.get("ask_user")
    assert tool is not None
    assert tool.kind == ToolKind.READ
    assert getattr(tool, "read_only", False) is True
    assert tool.is_mutating({"question": "Pick one"}) is False

    schema = tool.to_openai_schema()
    params = schema["parameters"]
    assert params["required"] == ["question"]
    assert set(params["properties"].keys()) >= {
        "question",
        "options",
        "multi_select",
        "input_type",
        "allow_custom",
    }

    prompt = get_system_prompt(cfg, tools=registry.get_tools())
    assert "ask_user" in prompt
    assert "options" in prompt


@pytest.mark.asyncio
async def test_ask_user_runs_in_plan_and_manual_modes_without_approval_gate(tmp_path: Path) -> None:
    from agent.session import Session

    cfg = Config(cwd=tmp_path)
    session = Session(cfg)

    async def forbid_approval(_confirmation):
        raise AssertionError("ask_user must never trigger approval confirmation")

    for mode in (ExecutionMode.PLAN, ExecutionMode.MANUAL):
        mgr = ApprovalManager(
            ApprovalPolicy.NEVER,
            tmp_path,
            confimation_callback=forbid_approval,
            execution_mode=mode,
        )

        async def _answer_soon() -> None:
            while not session.pending_user_inputs:
                await asyncio.sleep(0.01)
            req_id = next(iter(session.pending_user_inputs))
            assert session.resolve_user_input(req_id, "Choice A", skipped=False)

        responder = asyncio.create_task(_answer_soon())
        result = await session.tool_registry.invoke(
            "ask_user",
            {"question": "Choose environment", "options": ["Choice A", "Choice B"]},
            tmp_path,
            HookSystem(cfg),
            approval_manager=mgr,
            call_id="call-plan-check",
        )
        await responder
        assert result.success is True
        assert "Choice A" in result.output


@pytest.mark.asyncio
async def test_agent_loop_suspends_on_ask_user_and_resumes_on_submit_user_input(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    events: list[BridgeEvent] = []

    async def emit(ev: BridgeEvent) -> None:
        events.append(ev)

    cfg = Config(cwd=tmp_path)
    fake_llm = _FakeAskLLMClient(
        {
            "question": "Which database should we configure?",
            "options": ["PostgreSQL", "SQLite"],
            "multi_select": False,
            "input_type": "text",
            "allow_custom": True,
        }
    )

    monkeypatch.setattr("agent.session.LLMClient", lambda config: fake_llm)
    service = KrythService(cfg, emit=emit)
    await service.start()
    try:
        assert service._agent is not None and service._agent.session is not None
        session = service._agent.session

        await service.handle_command(
            CommandRequest(type="submit_prompt", id="sp-1", payload={"message": "Set up DB"})
        )

        for _ in range(500):
            if any(ev.type == "user_input_required" for ev in events):
                break
            await asyncio.sleep(0.02)

        req_events = [ev for ev in events if ev.type == "user_input_required"]
        assert len(req_events) == 1
        req_data = req_events[0].data
        assert req_data["session_id"] == session.session_id
        assert req_data["question"] == "Which database should we configure?"
        assert req_data["options"] == ["PostgreSQL", "SQLite"]
        req_id = req_data["request_id"]
        assert req_id in session.pending_user_inputs
        assert service._turn_task is not None and not service._turn_task.done()

        # Submit user's choice over bridge command
        await service.handle_command(
            CommandRequest(
                type="submit_user_input",
                id="ui-1",
                payload={
                    "session_id": session.session_id,
                    "request_id": req_id,
                    "answer": "PostgreSQL",
                    "skipped": False,
                },
            )
        )

        await asyncio.wait_for(service._turn_task, timeout=5.0)
        assert not session.pending_user_inputs
        assert any(ev.type == "user_input_resolved" and ev.data["request_id"] == req_id for ev in events)
        assert len(fake_llm.recorded_messages) == 2
        turn2_tool_msgs = [m for m in fake_llm.recorded_messages[1] if m.get("role") == "tool"]
        assert turn2_tool_msgs and "PostgreSQL" in turn2_tool_msgs[-1]["content"]
        end_events = [ev for ev in events if ev.type == "agent_end"]
        assert end_events and "PostgreSQL" in (end_events[-1].data.get("response") or "")
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_ask_user_secret_redacts_bridge_events_and_warns_model(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    events: list[BridgeEvent] = []

    async def emit(ev: BridgeEvent) -> None:
        events.append(ev)

    cfg = Config(cwd=tmp_path)
    secret_val = "sk-super-secret-token-987654"
    fake_llm = _FakeAskLLMClient(
        {
            "question": "Enter your API token",
            "options": [],
            "multi_select": False,
            "input_type": "secret",
            "allow_custom": True,
        }
    )

    monkeypatch.setattr("agent.session.LLMClient", lambda config: fake_llm)
    service = KrythService(cfg, emit=emit)
    await service.start()
    try:
        session = service._agent.session  # type: ignore[union-attr]
        await service.handle_command(
            CommandRequest(type="submit_prompt", id="sp-sec", payload={"message": "Configure token"})
        )

        for _ in range(500):
            if any(ev.type == "user_input_required" for ev in events):
                break
            await asyncio.sleep(0.02)

        req_id = next(ev.data["request_id"] for ev in events if ev.type == "user_input_required")
        await service.handle_command(
            CommandRequest(
                type="submit_user_input",
                id="ui-sec",
                payload={
                    "session_id": session.session_id,
                    "request_id": req_id,
                    "answer": secret_val,
                    "skipped": False,
                },
            )
        )
        await asyncio.wait_for(service._turn_task, timeout=5.0)  # type: ignore[arg-type]

        # Model sees instruction not to echo secret
        tool_msg = next(m for m in fake_llm.recorded_messages[1] if m.get("role") == "tool")
        assert "NEVER echo" in tool_msg["content"]
        assert secret_val in tool_msg["content"]

        # Bridge events sent to frontend must NEVER expose raw secret
        for ev in events:
            if ev.type in {"user_input_resolved", "tool_call_complete"}:
                serialized = str(ev.to_dict())
                assert secret_val not in serialized
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_interrupt_and_session_close_cancel_pending_ask_user_cleanly(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    events: list[BridgeEvent] = []

    async def emit(ev: BridgeEvent) -> None:
        events.append(ev)

    cfg = Config(cwd=tmp_path)
    fake_llm = _FakeAskLLMClient({"question": "Wait forever?", "options": ["A", "B"]})
    monkeypatch.setattr("agent.session.LLMClient", lambda config: fake_llm)
    service = KrythService(cfg, emit=emit)
    await service.start()
    try:
        session = service._agent.session  # type: ignore[union-attr]
        await service.handle_command(
            CommandRequest(type="submit_prompt", id="sp-int", payload={"message": "Run"})
        )
        for _ in range(500):
            if session.pending_user_inputs:
                break
            await asyncio.sleep(0.02)

        assert len(session.pending_user_inputs) == 1
        pending_future = next(iter(session.pending_user_inputs.values()))

        # Trigger user Stop/interrupt while suspended waiting for input
        await service.handle_command(CommandRequest(type="interrupt", id="int-1", payload={}))
        assert service._turn_task is not None
        await asyncio.wait_for(service._turn_task, timeout=5.0)

        assert pending_future.cancelled()
        assert not session.pending_user_inputs
        assert any(
            ev.type == "user_input_resolved" and ev.data.get("cancelled") is True
            for ev in events
        )
        assert any(
            ev.type == "agent_end" and ev.data.get("interruption_type") == "USER_CANCELLED"
            for ev in events
        )
    finally:
        await service.close()

    # Also verify Agent.__aexit__ cancels any pending futures directly
    agent = Agent(cfg)
    async with agent:
        assert agent.session is not None
        fut = asyncio.get_running_loop().create_future()
        agent.session.pending_user_inputs["ask-dangling"] = fut
    assert fut.cancelled()


@pytest.mark.asyncio
async def test_mcp_elicitation_routes_through_session_user_input(tmp_path: Path) -> None:
    from mcp import types as mcp_types
    from agent.session import Session

    cfg = Config(cwd=tmp_path)
    session = Session(cfg)
    client = MCPClient(
        "figma",
        MCPServerConfig(command="npx"),
        tmp_path,
        user_input_requester=session.request_user_input,
    )

    params_form = mcp_types.ElicitRequestFormParams(
        message="Enter workspace API token",
        requestedSchema={
            "type": "object",
            "properties": {
                "api_token": {
                    "type": "string",
                    "title": "API Token",
                    "description": "Personal token",
                }
            },
            "required": ["api_token"],
        },
    )

    async def _answer_elicit() -> None:
        while not session.pending_user_inputs:
            await asyncio.sleep(0.01)
        req_id, _fut = next(iter(session.pending_user_inputs.items()))
        payload = session.pending_user_input_payloads[req_id]
        assert payload["source"] == "mcp:figma"
        assert payload["input_type"] == "secret"
        session.resolve_user_input(req_id, "tok-abc-123", skipped=False)

    t = asyncio.create_task(_answer_elicit())
    res_form = await client._handle_elicitation(SimpleNamespace(), params_form)
    await t
    assert isinstance(res_form, mcp_types.ElicitResult)
    assert res_form.action == "accept"
    assert res_form.content == {"api_token": "tok-abc-123"}

    # Verify URL elicitation + skip ("Let KRYTH decide") -> action="decline"
    params_url = mcp_types.ElicitRequestURLParams(
        message="Authorize Figma OAuth",
        url="https://example.com/oauth",
        elicitationId="elicit-url-1",
    )

    async def _skip_elicit() -> None:
        while not session.pending_user_inputs:
            await asyncio.sleep(0.01)
        req_id = next(iter(session.pending_user_inputs))
        assert session.pending_user_input_payloads[req_id]["url"] == "https://example.com/oauth"
        session.resolve_user_input(req_id, "", skipped=True)

    t2 = asyncio.create_task(_skip_elicit())
    res_url = await client._handle_elicitation(SimpleNamespace(), params_url)
    await t2
    assert isinstance(res_url, mcp_types.ElicitResult)
    assert res_url.action == "decline"


@pytest.mark.asyncio
async def test_ask_user_exposed_and_traces_end_to_end_in_ask_and_all_modes(tmp_path: Path) -> None:
    """Verify `ask_user` stays in `tool_schemas` for ASK/PLAN/EDIT/AUTO and traces bridge round-trip."""
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    cfg = Config(cwd=tmp_path)
    events: list[BridgeEvent] = []

    async def emit(ev: BridgeEvent) -> None:
        events.append(ev)

    service = KrythService(cfg, emit=emit)
    captured_schemas: list[tuple[str, list[str], str]] = []

    class _ModeTracingLLM:
        def __init__(self) -> None:
            self._call = 0

        async def chat_completion(self, messages, tools=None, stream=True):
            del stream
            names = [t.get("name", "") for t in (tools or [])]
            sys_msg = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
            captured_schemas.append((cfg.execution_mode.value, names, str(sys_msg)))
            self._call += 1
            if self._call == 1:
                yield StreamEvent(
                    type=StreamEventType.TOOL_CALL_COMPLETE,
                    tool_call=ToolCall(
                        call_id="call-ask-mode-1",
                        name="ask_user",
                        arguments={
                            "question": "Which stack do you prefer?",
                            "options": ["React", "Vue", "Svelte"],
                        },
                    ),
                )
                yield StreamEvent(
                    type=StreamEventType.MESSAGE_COMPLETE,
                    usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
                )
                return

            tool_msgs = [m for m in messages if m.get("role") == "tool"]
            answer_txt = tool_msgs[-1].get("content", "") if tool_msgs else ""
            yield StreamEvent(
                type=StreamEventType.TEXT_DELTA,
                text_delta=TextDelta(content=f"Configured with: {answer_txt}"),
            )
            yield StreamEvent(
                type=StreamEventType.MESSAGE_COMPLETE,
                usage=TokenUsage(prompt_tokens=20, completion_tokens=8, total_tokens=28),
            )

        async def close(self) -> None:
            return None

    await service.start()
    try:
        assert service._agent is not None and service._agent.session is not None
        session = service._agent.session

        # 1) Verify `ask_user` is never filtered out across ASK (manual), PLAN, EDIT (accept_edits), AUTO
        for mode_cmd in ("manual", "plan", "accept_edits", "auto"):
            await service.handle_command(
                CommandRequest(type="set_mode", id=f"m-{mode_cmd}", payload={"mode": mode_cmd})
            )
            schema_names = [s["name"] for s in session.tool_registry.get_schemas()]
            assert "ask_user" in schema_names

        # 2) Switch to ASK mode (manual + on_request) and prompt "use tool ask question"
        await service.handle_command(
            CommandRequest(type="set_mode", id="m-ask", payload={"mode": "manual"})
        )
        await service.handle_command(
            CommandRequest(type="set_approval_policy", id="p-ask", payload={"policy": "on_request"})
        )
        session.client = _ModeTracingLLM()  # type: ignore[assignment]

        await service.handle_command(
            CommandRequest(
                type="submit_prompt",
                id="sp-ask-1",
                payload={"message": "use tool ask question"},
            )
        )

        # Wait for bridge to emit user_input_required while suspended in ASK mode
        for _ in range(500):
            if any(ev.type == "user_input_required" for ev in events):
                break
            await asyncio.sleep(0.02)

        ui_req = next((ev.data for ev in events if ev.type == "user_input_required"), None)
        assert ui_req is not None, f"events={[ev.type for ev in events]}"
        assert ui_req["session_id"] == session.session_id
        assert ui_req["question"] == "Which stack do you prefer?"
        assert ui_req["options"] == ["React", "Vue", "Svelte"]

        # Verify model received `ask_user` tool schema and mandatory tool instruction in ASK mode
        assert len(captured_schemas) >= 1
        mode_seen, tool_names_seen, sys_prompt_seen = captured_schemas[0]
        assert mode_seen == "manual"
        assert "ask_user" in tool_names_seen
        assert "MUST invoke `ask_user" in sys_prompt_seen

        # Answer interactively from UI via submit_user_input -> resolves and resumes loop
        await service.handle_command(
            CommandRequest(
                type="submit_user_input",
                id="sui-ask-1",
                payload={
                    "session_id": ui_req["session_id"],
                    "request_id": ui_req["request_id"],
                    "answer": "React",
                    "skipped": False,
                },
            )
        )

        assert service._turn_task is not None
        await asyncio.wait_for(service._turn_task, timeout=5.0)

        assert any(
            ev.type == "user_input_resolved"
            and ev.data.get("request_id") == ui_req["request_id"]
            and ev.data.get("answered") is True
            for ev in events
        )
        assert any(
            ev.type == "text_complete" and "User answered: React" in (ev.data.get("content") or "")
            for ev in events
        )
        assert any(ev.type == "agent_end" for ev in events)
    finally:
        await service.close()
