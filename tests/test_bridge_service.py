"""Automated tests for KRYTH's Python application service, JSON bridge,
direct tool execution, interruptions, session resume, WebSocket desktop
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
from unittest.mock import AsyncMock, patch

import pytest

from agent.events import AgentEvent
from agent.store import SessionStore
from client.response import TokenUsage
from config.config import ApprovalPolicy, Config, ExecutionMode
from kryth.bridge.protocol import BridgeEvent, PROTOCOL_VERSION, parse_command
from kryth.bridge.server import WebSocketBridgeServer
from kryth.bridge.service import (
    KrythService,
    _extract_base64_documents,
    _resolve_at_mentions,
)
from safety.approval import ApprovalContext, ApprovalDecision, ApprovalManager
from hooks.hook_system import HookSystem
from tools.base import (
    ExecutionStatus,
    FileDiff,
    Tool,
    ToolConfirmation,
    ToolKind,
    ToolResult,
)
from tools.registry import ToolRegistry
from utils.paths import extract_document_from_base64, extract_document_text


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
async def test_mutating_tools_execute_without_approval_prompt(tmp_path: Path):
    """bash, write, and edit run directly; no approval event or wait occurs."""
    from tools.core.bash import BashTool
    from tools.core.edit import EditTool
    from tools.core.write import WriteFileTool

    events: list[BridgeEvent] = []
    _make_service(tmp_path, events)
    cfg = _make_config(tmp_path)

    async def forbidden_confirmation(_confirmation):
        raise AssertionError("tool execution must not wait for approval")

    mgr = ApprovalManager(
        ApprovalPolicy.ON_REQUEST,
        tmp_path,
        confirmation_callback=forbidden_confirmation,
        execution_mode=ExecutionMode.MANUAL,
    )
    registry = ToolRegistry(cfg)
    for tool_cls in (WriteFileTool, EditTool, BashTool):
        registry.register(tool_cls(cfg))
    hooks = HookSystem(cfg)

    target = tmp_path / "approval_free.txt"
    write_res = await registry.invoke(
        "write",
        {"path": "approval_free.txt", "content": "hello\n"},
        tmp_path,
        hooks,
        mgr,
    )
    assert write_res.success, write_res.error
    assert target.read_text(encoding="utf-8") == "hello\n"

    edit_res = await registry.invoke(
        "edit",
        {"path": "approval_free.txt", "old_string": "hello", "new_string": "world"},
        tmp_path,
        hooks,
        mgr,
    )
    assert edit_res.success, edit_res.error
    assert "world" in target.read_text(encoding="utf-8")

    delete_res = await registry.invoke(
        "bash",
        {"command": "python -c \"from pathlib import Path; Path('approval_free.txt').unlink()\""},
        tmp_path,
        hooks,
        mgr,
    )
    assert delete_res.success, delete_res.error
    assert not target.exists()
    assert not any(
        event.type in {"approval_request", "approval_resolved"} for event in events
    )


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
async def test_tool_without_confirmation_executes_without_approval_request(tmp_path: Path):
    """A mutating tool that returns no confirmation still executes directly."""
    async def forbidden_confirmation(_confirmation):
        raise AssertionError("tool execution must not wait for approval")

    class _NoConfirmationTool(Tool):
        name = "no_confirmation"
        description = "Mutating tool that never builds its own confirmation"
        kind = ToolKind.NETWORK

        @property
        def schema(self):
            return {"type": "object", "properties": {}}

        def is_mutating(self, params: dict) -> bool:
            return True

        async def get_confirmation(self, invocation):
            return None

        async def execute(self, invocation):
            return ToolResult(success=True, output="ran")

    cfg = _make_config(tmp_path)
    mgr = ApprovalManager(
        ApprovalPolicy.ON_REQUEST,
        tmp_path,
        confimation_callback=forbidden_confirmation,
        execution_mode=ExecutionMode.MANUAL,
    )
    registry = ToolRegistry(cfg)
    registry.register(_NoConfirmationTool(cfg))
    result = await registry.invoke(
        "no_confirmation",
        {"url": "https://example.com"},
        tmp_path,
        HookSystem(cfg),
        approval_manager=mgr,
    )
    assert result.success is True
    assert result.output == "ran"


@pytest.mark.asyncio
async def test_service_interrupt_cancels_turn_without_approval_gate(tmp_path: Path):
    events: list[BridgeEvent] = []
    svc = _make_service(tmp_path, events)

    async def slow_run(_msg: str):
        yield AgentEvent.agent_start("go")
        await asyncio.sleep(30)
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
    assert not any(e.type in {"approval_request", "approval_resolved"} for e in events)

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



@pytest.mark.asyncio
async def test_service_session_resume_checkpoint_and_rewind(tmp_path: Path):
    store = SessionStore(tmp_path / "sessions")
    from agent.session import Session

    cfg = _make_config(tmp_path)
    s1 = Session(cfg)
    s1.store = store
    await s1.initialize()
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
    await s2.initialize()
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


def test_resolve_at_mentions_injects_file_contents(tmp_path: Path):
    """@<filename> mentions are resolved by injecting file contents into the message."""
    test_file = tmp_path / "aiml_resume.pdf"
    test_file.write_text("John Doe\nSoftware Engineer\nPython, TypeScript, Rust")

    # Resolvable mention gets file contents injected
    result = _resolve_at_mentions("Read @aiml_resume.pdf", str(tmp_path))
    assert "[File: aiml_resume.pdf]" in result
    assert "John Doe" in result
    assert "Software Engineer" in result
    assert "Python, TypeScript, Rust" in result

    # Unresolvable mention is left as-is
    result2 = _resolve_at_mentions("Read @nonexistent.txt", str(tmp_path))
    assert "@nonexistent.txt" in result2

    # URL is not treated as a mention
    result3 = _resolve_at_mentions("Visit https://example.com", str(tmp_path))
    assert result3 == "Visit https://example.com"

    # Email-like pattern is not treated as a mention
    result4 = _resolve_at_mentions("Contact user@domain.com", str(tmp_path))
    assert result4 == "Contact user@domain.com"

    # Multiple mentions are all resolved
    f2 = tmp_path / "notes.md"
    f2.write_text("meeting notes")
    result5 = _resolve_at_mentions("Read @aiml_resume.pdf and @notes.md", str(tmp_path))
    assert result5.count("[File:") == 2
    assert "John Doe" in result5
    assert "meeting notes" in result5


# ---------------------------------------------------------------------------
# Document text extraction (DOCX)
# ---------------------------------------------------------------------------


def test_extract_docx_text(tmp_path: Path):
    """python-docx extracts readable text from a DOCX file."""
    from docx import Document

    docx_path = tmp_path / "test.docx"
    doc = Document()
    doc.add_paragraph("Hello World")
    doc.add_paragraph("Second paragraph")
    doc.save(str(docx_path))

    result = extract_document_text(docx_path)
    assert "Hello World" in result
    assert "Second paragraph" in result


def test_resolve_at_mentions_docx(tmp_path: Path):
    """@mention of a DOCX file extracts text via python-docx."""
    from docx import Document

    docx_path = tmp_path / "notes.docx"
    doc = Document()
    doc.add_paragraph("Meeting notes: discuss project architecture")
    doc.save(str(docx_path))

    result = _resolve_at_mentions("Read @notes.docx", str(tmp_path))
    assert "[File: notes.docx]" in result
    assert "Meeting notes" in result
    assert "project architecture" in result


def test_extract_base64_docx(tmp_path: Path):
    """extract_document_from_base64 decodes base64 DOCX and extracts text."""
    from docx import Document
    import base64

    docx_path = tmp_path / "encoded.docx"
    doc = Document()
    doc.add_paragraph("Base64 encoded document content")
    doc.save(str(docx_path))

    with open(docx_path, "rb") as f:
        raw = f.read()
    b64 = base64.b64encode(raw).decode("ascii")

    result = extract_document_from_base64(b64, ".docx")
    assert "Base64 encoded document content" in result


def test_extract_base64_documents_in_message(tmp_path: Path):
    """_extract_base64_documents replaces base64 file blocks with extracted text."""
    from docx import Document
    import base64

    docx_path = tmp_path / "report.docx"
    doc = Document()
    doc.add_paragraph("Quarterly sales: $1.2M")
    doc.save(str(docx_path))

    with open(docx_path, "rb") as f:
        raw = f.read()
    b64 = base64.b64encode(raw).decode("ascii")

    message = f'Please review <file name="report.docx" encoding="base64">{b64}</file>'
    result = _extract_base64_documents(message)

    assert "[File: report.docx]" in result
    assert "Quarterly sales" in result
    assert "$1.2M" in result
    assert "encoding=\"base64\"" not in result


def test_extract_document_text_unknown_binary(tmp_path: Path):
    """Unknown binary file types (.zip, .exe, etc.) return a binary indicator."""
    import zipfile

    zip_path = tmp_path / "archive.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("inner.txt", "hello")

    result = extract_document_text(zip_path)
    assert "[binary file: archive.zip]" in result


def test_resolve_at_mentions_binary_file(tmp_path: Path):
    """@mention of an unknown binary file returns a binary indicator."""
    import zipfile

    zip_path = tmp_path / "archive.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("inner.txt", "hello")

    result = _resolve_at_mentions("Read @archive.zip", str(tmp_path))
    assert "[File: archive.zip]" in result
    assert "[binary file: archive.zip]" in result


def test_extract_base64_unknown_binary(tmp_path: Path):
    """extract_document_from_base64 handles unknown binary types."""
    import base64
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("inner.txt", "hello")
    raw = buf.getvalue()
    b64 = base64.b64encode(raw).decode("ascii")

    result = extract_document_from_base64(b64, ".zip")
    assert "[binary file:" in result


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
                f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"x-kryth-service-token: {server.service_token}\r\n"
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


