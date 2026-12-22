"""Tests for desktop-only bridge hardening and agent runtime caps."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import struct
from types import SimpleNamespace

import pytest

from agent.agent import should_retry_tool_result
from agent.session import Session
from config.config import Config
from context.compaction import ChatCompactor
from kryth.bridge.server import WebSocketBridgeServer


class _FakeService:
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


async def _open_ws(port: int):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    handshake = (
        f"GET /ws HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
        "Upgrade: websocket\r\nConnection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
    )
    writer.write(handshake.encode("ascii"))
    await writer.drain()
    response = await reader.readuntil(b"\r\n\r\n")
    assert b"101 Switching Protocols" in response
    return reader, writer


def _send_ws_text(writer, text: str) -> None:
    data = text.encode("utf-8")
    mask = b"\x01\x02\x03\x04"
    masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(data))
    header = bytearray([0x81, 0x80 | len(data)])
    writer.write(bytes(header) + mask + masked)


async def _read_ws_frame(reader) -> dict:
    head = await reader.readexactly(2)
    length = head[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    payload = await reader.readexactly(length)
    return json.loads(payload.decode("utf-8"))


async def _make_server(monkeypatch, tmp_path):
    cfg = Config(cwd=tmp_path)
    server = WebSocketBridgeServer(cfg, host="127.0.0.1", port=0)
    service = _FakeService()

    async def fake_ensure():
        return service, False

    monkeypatch.setattr(server, "_ensure_service", fake_ensure)
    port = await server.start()
    return server, service, port


@pytest.mark.asyncio
async def test_websocket_requires_first_message_session_token(monkeypatch, tmp_path):
    server, _service, port = await _make_server(monkeypatch, tmp_path)
    try:
        reader, writer = await _open_ws(port)

        _send_ws_text(writer, json.dumps({"type": "authenticate", "payload": {"token": "wrong"}}))
        await writer.drain()
        head = await reader.readexactly(2)
        assert head[0] & 0x0F == 0x8  # close frame
        writer.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_websocket_accepts_correct_first_message_token(monkeypatch, tmp_path):
    server, _service, port = await _make_server(monkeypatch, tmp_path)
    try:
        reader, writer = await _open_ws(port)
        _send_ws_text(
            writer,
            json.dumps({"type": "authenticate", "payload": {"token": server.service_token}}),
        )
        await writer.drain()
        event = await asyncio.wait_for(_read_ws_frame(reader), timeout=5)
        assert event["type"] == "session_ready"
        writer.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_disconnect_cancels_pending_interactive_futures(monkeypatch, tmp_path):
    server, service, port = await _make_server(monkeypatch, tmp_path)
    try:
        reader, writer = await _open_ws(port)
        _send_ws_text(
            writer,
            json.dumps({"type": "authenticate", "payload": {"token": server.service_token}}),
        )
        await writer.drain()
        await asyncio.wait_for(_read_ws_frame(reader), timeout=5)

        writer.close()
        await writer.wait_closed()
        await asyncio.wait_for(service.user_inputs_cancelled.wait(), timeout=5)
        await asyncio.wait_for(service.mcp_auths_cancelled.wait(), timeout=5)
    finally:
        await server.stop()


def test_config_exposes_global_budget_and_interaction_timeout():
    cfg = Config()
    assert cfg.max_total_turns > 0
    assert cfg.max_total_tokens > 0
    assert cfg.interaction_timeout == 300.0


def test_mutating_and_non_transient_tools_are_never_auto_retried():
    class _Tool:
        def __init__(self, mutating: bool) -> None:
            self._mutating = mutating

        def is_mutating(self, _params) -> bool:
            return self._mutating

    transient = SimpleNamespace(
        success=False,
        metadata={"error_category": "network", "error_retryable": True},
    )
    assert should_retry_tool_result(_Tool(False), {}, transient) is True
    assert should_retry_tool_result(_Tool(True), {}, transient) is False
    assert (
        should_retry_tool_result(
            _Tool(False), {}, SimpleNamespace(success=False, metadata={"error_category": "runtime"})
        )
        is False
    )


def test_compaction_pins_resume_summary_and_shadow_checkpoint():
    compactor = ChatCompactor(client=None, config=None)
    message = compactor._build_continuation_message(
        "summary",
        task_snapshot={
            "task_id": "t1",
            "status": "in_progress",
            "resume_summary": "Plan: [1] build (completed); [2] test (pending)",
            "shadow_git_checkpoint": "abc123",
        },
    )
    assert "PINNED STATE" in message
    assert "Plan: [1] build (completed); [2] test (pending)" in message
    assert "abc123" in message


@pytest.mark.asyncio
async def test_background_mcp_init_times_out_per_server():
    class _Manager:
        def __init__(self) -> None:
            self._initialized = False

        def _load_catalog_cache(self) -> None:
            pass

        async def connect_server(self, _name, _cfg):
            await asyncio.sleep(5)

        def register_tools(self, _registry) -> None:
            pass

    session = Session.__new__(Session)
    session.config = SimpleNamespace(
        mcp_servers={
            "slow": SimpleNamespace(enabled=True, eager=True, startup_timeout=0.01),
        }
    )
    session.mcp_manager = _Manager()
    session.tool_registry = SimpleNamespace()
    statuses: list[dict] = []

    async def on_status(payload):
        statuses.append(payload)

    session.mcp_status_callback = on_status
    await Session._initialize_mcp_in_background(session)

    assert any(s["status"] == "failed" and s["name"] == "slow" for s in statuses)
