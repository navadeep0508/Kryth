"""Automated tests for KRYTH's Python application service, JSON bridge,
ApprovalManager enforcement, interruptions, session resume, WebSocket desktop
compatibility, and CLI compatibility.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import struct
from types import SimpleNamespace
from unittest.mock import patch

from click.testing import CliRunner
import pytest

from agent.events import AgentEvent
from agent.store import SessionStore
from client.response import TokenUsage
from config.config import ApprovalPolicy, Config, ExecutionMode
from kryth.bridge.protocol import BridgeEvent, PROTOCOL_VERSION, parse_command
from kryth.bridge.server import WebSocketBridgeServer
from kryth.bridge.service import KrythService
from kryth.tui_launcher import is_opentui_available
from safety.approval import ApprovalContext, ApprovalDecision, ApprovalManager
from tools.base import ExecutionStatus, FileDiff, ToolConfirmation, ToolResult


# ---------------------------------------------------------------------------
# Protocol parsing
# ---------------------------------------------------------------------------


def test_parse_command_accepts_payload_and_flat_fields():
    cmd = parse_command('{"id": "1", "type": "submit_prompt", "payload": {"message": "hi"}}')
    assert cmd.id == "1"
    assert cmd.type == "submit_prompt"
    assert cmd.payload == {"message": "hi"}

    flat = parse_command({"type": "set_mode", "mode": "plan"})
    assert flat.type == "set_mode"
    assert flat.payload == {"mode": "plan"}


def test_parse_command_rejects_invalid_messages():
    with pytest.raises(ValueError):
        parse_command("{}")
    with pytest.raises(ValueError):
        parse_command('["not-an-object"]')


# ---------------------------------------------------------------------------
# Helpers for service tests with fake Agent
# ---------------------------------------------------------------------------


def _make_config(tmp_path: Path) -> Config:
    cfg = Config(cwd=tmp_path)
    cfg.model_name = "test/model-1"
    return cfg


def _make_service(
    tmp_path: Path,
    events: list[BridgeEvent],
    *,
    resume: str | None = None,
) -> KrythService:
    async def emit(ev: BridgeEvent) -> None:
        events.append(ev)

    return KrythService(_make_config(tmp_path), emit=emit, resume=resume)


# ---------------------------------------------------------------------------
# Service lifecycle, streaming, approvals, interruptions, sessions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_service_initializes_and_emits_session_ready(tmp_path: Path):
    events: list[BridgeEvent] = []
    svc = _make_service(tmp_path, events)

    with patch("kryth.bridge.service.Agent") as MockAgent:
        fake_session = SimpleNamespace(
            session_id="12345678-aaaa-bbbb-cccc-1234567890ab",
            short_id="12345678",
            title="(untitled)",
            turns=0,
            context_manager=SimpleNamespace(message_count=0, history=[]),
            project_context=SimpleNamespace(git_branch="main"),
            tool_registry=SimpleNamespace(get=lambda _name: None),
            store=SessionStore(tmp_path / "sessions"),
        )
        fake_agent = SimpleNamespace(
            session=fake_session,
            resumed=None,
            __aenter__=lambda self=None: asyncio.sleep(0, result=fake_agent),
            __aexit__=lambda *a: asyncio.sleep(0),
        )
        # AsyncMock-friendly __aenter__/__aexit__
        async def aenter():
            return fake_agent

        async def aexit(*_a):
            return None

        fake_agent.__aenter__ = aenter
        fake_agent.__aexit__ = aexit
        MockAgent.return_value = fake_agent

        await svc.start()
        assert any(ev.type == "session_ready" for ev in events)
        ready = next(ev for ev in events if ev.type == "session_ready")
        assert ready.to_dict()["protocol"] == PROTOCOL_VERSION
        assert ready.data["short_id"] == "12345678"
        assert ready.data["git_branch"] == "main"
        assert ready.data["model"] == "test/model-1"
        await svc.close()
        assert any(ev.type == "shutdown_ack" for ev in events)


@pytest.mark.asyncio
async def test_service_streams_text_tools_and_usage(tmp_path: Path):
    events: list[BridgeEvent] = []
    svc = _make_service(tmp_path, events)

    async def fake_run(message: str):
        yield AgentEvent.agent_start(message)
        yield AgentEvent.text_delta("Hello ")
        yield AgentEvent.text_delta("world")
        yield AgentEvent.text_complete("Hello world")
        yield AgentEvent.tool_call_start("c1", "read", {"path": str(tmp_path / "a.py")})
        yield AgentEvent.tool_call_complete(
            "c1",
            "read",
            ToolResult.success_result(
                "     1|print('ok')",
                metadata={"path": str(tmp_path / "a.py"), "total_lines": 1},
            ),
        )
        yield AgentEvent.usage(
            TokenUsage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
            TokenUsage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
        )
        yield AgentEvent.agent_end(
            "Hello world",
            execution_status=ExecutionStatus.TASK_COMPLETED,
            task_checkpoint={"status": "completed"},
        )

    fake_session = SimpleNamespace(
        session_id="sess-1",
        short_id="sess-1",
        title="test",
        turns=1,
        context_manager=SimpleNamespace(message_count=2, history=[]),
        project_context=None,
        tool_registry=SimpleNamespace(
            get=lambda name: SimpleNamespace(kind=SimpleNamespace(value="read"))
            if name == "read"
            else None
        ),
        development_supervisor=SimpleNamespace(state={"task_checkpoint": {"status": "completed"}}),
        store=SessionStore(tmp_path / "sessions"),
    )
    svc._agent = SimpleNamespace(session=fake_session, run=fake_run, resumed=None)

    await svc.handle_command(parse_command({"id": "p1", "type": "submit_prompt", "payload": {"message": "read a.py"}}))
    assert svc._turn_task is not None
    await svc._turn_task

    types = [e.type for e in events]
    assert "agent_start" in types
    assert types.count("text_delta") == 2
    assert "text_complete" in types
    assert "tool_call_start" in types
    assert "tool_call_complete" in types
    assert "usage" in types
    assert "agent_end" in types

    end_ev = next(e for e in events if e.type == "agent_end")
    assert end_ev.data["summary"]["completed"] is True
    assert end_ev.data["summary"]["files_inspected"] == 1


@pytest.mark.asyncio
async def test_service_approval_flow_allow_once_session_and_reject(tmp_path: Path):
    events: list[BridgeEvent] = []
    svc = _make_service(tmp_path, events)

    confirmation = ToolConfirmation(
        tool_name="bash",
        params={"command": "echo hi"},
        description="Execute: echo hi",
        command="echo hi",
        risk_level="low",
        shell_type="bash",
    )

    # 1. allow_once approves single call without caching
    task1 = asyncio.create_task(svc._confirm_tool(confirmation))
    await asyncio.sleep(0.02)
    req1 = next(e for e in events if e.type == "approval_request")
    assert req1.data["command"] == "echo hi"
    assert req1.data["tool_name"] == "bash"
    await svc.handle_command(
        parse_command(
            {
                "type": "approval_response",
                "payload": {"request_id": req1.data["request_id"], "action": "allow_once"},
            }
        )
    )
    assert await task1 is True

    # 2. reject fails closed
    events.clear()
    task2 = asyncio.create_task(svc._confirm_tool(confirmation))
    await asyncio.sleep(0.02)
    req2 = next(e for e in events if e.type == "approval_request")
    await svc.handle_command(
        parse_command(
            {
                "type": "approval_response",
                "payload": {"request_id": req2.data["request_id"], "action": "reject"},
            }
        )
    )
    assert await task2 is False

    # 3. allow_session approves and caches signature for future calls
    events.clear()
    task3 = asyncio.create_task(svc._confirm_tool(confirmation))
    await asyncio.sleep(0.02)
    req3 = next(e for e in events if e.type == "approval_request")
    await svc.handle_command(
        parse_command(
            {
                "type": "approval_response",
                "payload": {"request_id": req3.data["request_id"], "action": "allow_session"},
            }
        )
    )
    assert await task3 is True

    events.clear()
    assert await svc._confirm_tool(confirmation) is True
    assert not any(e.type == "approval_request" for e in events)


@pytest.mark.asyncio
async def test_service_approval_cannot_bypass_plan_mode(tmp_path: Path):
    """Backend ApprovalManager enforcement remains authoritative."""
    mgr = ApprovalManager(ApprovalPolicy.ON_REQUEST, tmp_path, execution_mode=ExecutionMode.PLAN)
    decision = await mgr.check_approval(
        ApprovalContext(
            tool_name="bash",
            params={"command": "echo hi"},
            is_mutating=True,
            affected_paths=[],
            command="echo hi",
        )
    )
    assert decision == ApprovalDecision.REJECTED


@pytest.mark.asyncio
async def test_service_interrupt_cancels_turn_and_pending_approval(tmp_path: Path):
    events: list[BridgeEvent] = []
    svc = _make_service(tmp_path, events)

    async def slow_run(_msg: str):
        yield AgentEvent.agent_start("go")
        await svc._confirm_tool(
            ToolConfirmation(
                tool_name="bash",
                params={"command": "sleep 10"},
                description="Execute: sleep 10",
                command="sleep 10",
            )
        )
        yield AgentEvent.agent_end("done")

    fake_session = SimpleNamespace(
        session_id="sess-int",
        short_id="sess-int",
        title="int",
        turns=1,
        context_manager=SimpleNamespace(message_count=1, history=[]),
        project_context=None,
        tool_registry=SimpleNamespace(get=lambda _n: None),
        development_supervisor=SimpleNamespace(state={"task_checkpoint": {"status": "running"}}),
        store=SessionStore(tmp_path / "sessions"),
    )
    svc._agent = SimpleNamespace(
        session=fake_session,
        run=slow_run,
        resumed=None,
        interruption_type=None,
        interruption_reason=None,
    )

    await svc.handle_command(parse_command({"type": "submit_prompt", "payload": {"message": "go"}}))
    await asyncio.sleep(0.05)
    assert any(e.type == "approval_request" for e in events)

    await svc.handle_command(parse_command({"type": "interrupt", "payload": {}}))
    assert svc._turn_task is not None
    await svc._turn_task

    end_ev = next(e for e in events if e.type == "agent_end")
    assert end_ev.data["interruption_type"] == "USER_CANCELLED"
    assert svc._agent_state == "idle"


@pytest.mark.asyncio
async def test_service_mode_and_policy_switching(tmp_path: Path):
    events: list[BridgeEvent] = []
    svc = _make_service(tmp_path, events)
    approval_mgr = ApprovalManager(ApprovalPolicy.ON_REQUEST, tmp_path, execution_mode=ExecutionMode.AUTO)
    svc._agent = SimpleNamespace(
        session=SimpleNamespace(
            execution_mode=ExecutionMode.AUTO,
            approval_manager=approval_mgr,
        )
    )

    await svc.handle_command(parse_command({"type": "set_mode", "payload": {"cycle": True}}))
    assert svc.config.execution_mode == ExecutionMode.MANUAL
    assert approval_mgr.execution_mode == ExecutionMode.MANUAL

    await svc.handle_command(parse_command({"type": "set_mode", "payload": {"mode": "plan"}}))
    assert svc.config.execution_mode == ExecutionMode.PLAN
    assert approval_mgr.execution_mode == ExecutionMode.PLAN

    await svc.handle_command(parse_command({"type": "set_approval_policy", "payload": {"policy": "auto_edit"}}))
    assert svc.config.approval == ApprovalPolicy.AUTO_EDIT
    assert approval_mgr.approval_policy == ApprovalPolicy.AUTO_EDIT


@pytest.mark.asyncio
async def test_service_session_resume_checkpoint_and_rewind(tmp_path: Path):
    store = SessionStore(tmp_path / "sessions")
    from agent.session import Session

    cfg = _make_config(tmp_path)
    s1 = Session(cfg)
    s1.store = store
    await s1.initalize()
    s1.inc_turn()
    s1.note_prompt("first prompt")
    s1.context_manager.add_user_message("first prompt")
    s1.context_manager.add_assistant_message("first reply")
    cp1 = s1.save_checkpoint(label="cp-one", auto=False)
    assert cp1 is not None

    s1.inc_turn()
    s1.context_manager.add_user_message("second prompt")
    cp2 = s1.save_checkpoint(label="cp-two", auto=False)
    assert cp2 is not None

    events: list[BridgeEvent] = []
    svc = _make_service(tmp_path, events)
    s2 = Session(cfg)
    s2.store = store
    await s2.initalize()
    svc._agent = SimpleNamespace(session=s2, resumed=None)

    await svc.handle_command(parse_command({"id": "r1", "type": "resume_session", "payload": {"session_id": s1.short_id}}))
    res = next(e for e in events if e.request_id == "r1")
    assert res.data["ok"] is True
    assert s2.session_id == s1.session_id
    assert s2.turns == 2

    await svc.handle_command(parse_command({"id": "w1", "type": "rewind_checkpoint", "payload": {"checkpoint_id": cp1.id}}))
    w_res = next(e for e in events if e.request_id == "w1")
    assert w_res.data["ok"] is True
    assert s2.turns == 1


# ---------------------------------------------------------------------------
# Desktop (Vulcan Code) WebSocket bridge compatibility
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_websocket_bridge_server_for_desktop_clients(tmp_path: Path):
    cfg = _make_config(tmp_path)
    server = WebSocketBridgeServer(cfg, host="127.0.0.1", port=0)

    with patch("kryth.bridge.service.Agent") as MockAgent:
        fake_session = SimpleNamespace(
            session_id="ws-session-1234",
            short_id="ws-sessi",
            title="(untitled)",
            turns=0,
            execution_mode=ExecutionMode.AUTO,
            approval_manager=ApprovalManager(ApprovalPolicy.ON_REQUEST, tmp_path),
            context_manager=SimpleNamespace(message_count=0, history=[]),
            project_context=None,
            tool_registry=SimpleNamespace(get=lambda _n: None),
            store=SessionStore(tmp_path / "sessions"),
        )
        fake_agent = SimpleNamespace(session=fake_session, resumed=None)

        async def aenter():
            return fake_agent

        async def aexit(*_a):
            return None

        fake_agent.__aenter__ = aenter
        fake_agent.__aexit__ = aexit
        MockAgent.return_value = fake_agent

        port = await server.start()
        assert port > 0
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            handshake = (
                f"GET /?token={server.service_token} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            )
            writer.write(handshake.encode("ascii"))
            await writer.drain()
            resp = await reader.readuntil(b"\r\n\r\n")
            assert b"101 Switching Protocols" in resp

            async def read_ws_frame() -> dict:
                head = await reader.readexactly(2)
                length = head[1] & 0x7F
                if length == 126:
                    length = struct.unpack("!H", await reader.readexactly(2))[0]
                elif length == 127:
                    length = struct.unpack("!Q", await reader.readexactly(8))[0]
                payload = await reader.readexactly(length)
                return json.loads(payload.decode("utf-8"))

            def send_ws_text(text: str) -> None:
                data = text.encode("utf-8")
                mask = b"\x01\x02\x03\x04"
                masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
                header = bytearray([0x81, 0x80 | len(data)])
                writer.write(bytes(header) + mask + masked)

            ev1 = await read_ws_frame()
            assert ev1["type"] == "session_ready"
            assert ev1["data"]["short_id"] == "ws-sessi"

            send_ws_text(json.dumps({"id": "ws-1", "type": "shutdown", "payload": {}}))
            await writer.drain()
            ev2 = await read_ws_frame()
            assert ev2["type"] == "command_result"
            assert ev2["request_id"] == "ws-1"
            writer.close()
        finally:
            await server.stop()


# ---------------------------------------------------------------------------
# CLI compatibility and legacy TUI fallback
# ---------------------------------------------------------------------------


def test_cli_commands_and_legacy_flag_remain_available():
    import main as cli_main

    runner = CliRunner()
    res = runner.invoke(cli_main.main, ["--help"])
    assert res.exit_code == 0
    assert "--legacy-tui" in res.output
    assert "--resume" in res.output
    assert "--continue" in res.output
    assert "--cwd" in res.output
    for sub in ("run", "setup", "login", "logout", "sessions", "upgrade", "bridge"):
        assert sub in res.output


def test_opentui_availability_and_legacy_fallback_path(tmp_path: Path):
    import main as cli_main

    available, _reason = is_opentui_available()
    assert available is True

    runner = CliRunner()
    with patch("main.load_config", return_value=_make_config(tmp_path)), patch(
        "main.SetupWizard"
    ) as MockWizard, patch("main.Repl") as MockRepl, patch.object(
        Config, "validate", return_value=[]
    ):
        MockWizard.return_value.is_first_launch.return_value = False
        MockRepl.return_value.run = lambda: asyncio.sleep(0)
        res = runner.invoke(cli_main.main, ["--legacy-tui"])
        assert res.exit_code == 0
        MockRepl.assert_called_once()
