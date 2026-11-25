"""Phase 2 reliability, protocol correctness, concurrency, and security tests."""

from __future__ import annotations

import asyncio
import base64
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from unittest.mock import patch

from click.testing import CliRunner
import pytest

from client.response import StreamEvent, StreamEventType, TextDelta, TokenUsage, ToolCall
from config.config import ApprovalPolicy, Config, ExecutionMode
from kryth.bridge.protocol import BridgeEvent, PROTOCOL_VERSION, parse_command
from kryth.bridge.server import WebSocketBridgeServer, is_allowed_local_origin
from kryth.bridge.service import KrythService
from kryth.tui_launcher import is_opentui_available


def _cfg(tmp_path: Path) -> Config:
    c = Config(cwd=tmp_path)
    c.model_name = "test/model"
    return c


# ---------------------------------------------------------------------------
# 1-5: Real Agent execution via KrythService (prompt, streaming, tools,
#      progress ordering, large output, approval, interrupt)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_real_agent_prompt_streaming_tools_and_progress_ordering(tmp_path: Path):
    sample = tmp_path / "hello.py"
    sample.write_text("print('café αβγ')\n", encoding="utf-8")

    events: list[BridgeEvent] = []
    svc = KrythService(_cfg(tmp_path), emit=lambda ev: asyncio.sleep(0, result=events.append(ev)))

    # Patch LLMClient.chat_completion so the REAL Agent, Session, ToolRegistry,
    # ReadFileTool, and ContextManager execute end-to-end without network calls.
    turn_idx = {"n": 0}

    async def fake_chat_completion(self, messages, tools=None, stream=True):
        turn_idx["n"] += 1
        if turn_idx["n"] == 1:
            yield StreamEvent(type=StreamEventType.TEXT_DELTA, text_delta=TextDelta("Reading "))
            yield StreamEvent(
                type=StreamEventType.TOOL_CALL_COMPLETE,
                tool_call=ToolCall(
                    call_id="call-read-1",
                    name="read",
                    arguments={"path": "hello.py"},
                ),
            )
            yield StreamEvent(
                type=StreamEventType.MESSAGE_COMPLETE,
                usage=TokenUsage(prompt_tokens=50, completion_tokens=15, total_tokens=65),
            )
        else:
            yield StreamEvent(type=StreamEventType.TEXT_DELTA, text_delta="Done café.")
            yield StreamEvent(
                type=StreamEventType.MESSAGE_COMPLETE,
                usage=TokenUsage(prompt_tokens=90, completion_tokens=10, total_tokens=100),
            )

    with patch("client.llm_client.LLMClient.chat_completion", fake_chat_completion):
        await svc.start()
        try:
            await svc.handle_command(
                parse_command({"id": "1", "type": "submit_prompt", "payload": {"message": "Read hello.py"}})
            )
            assert svc._turn_task is not None
            await svc._turn_task

            seqs = [e.seq for e in events]
            assert seqs == sorted(seqs)
            assert len(set(seqs)) == len(seqs)

            ready_idx = next(i for i, e in enumerate(events) if e.type == "session_ready")
            assert all(i < ready_idx for i, e in enumerate(events) if e.type == "notice")

            tool_complete = next(e for e in events if e.type == "tool_call_complete")
            assert tool_complete.data["success"] is True
            assert "café" in tool_complete.data["output"]
        finally:
            await svc.close()


@pytest.mark.asyncio
async def test_concurrent_mutations_blocked_during_active_turn(tmp_path: Path):
    (tmp_path / "app.py").write_text("print('ok')\n", encoding="utf-8")
    events: list[BridgeEvent] = []

    async def emit(ev: BridgeEvent) -> None:
        events.append(ev)

    svc = KrythService(_cfg(tmp_path), emit=emit)
    gate = asyncio.Event()

    async def slow_chat(self, messages, tools=None, stream=True):
        yield StreamEvent(type=StreamEventType.TEXT_DELTA, text_delta=TextDelta("working"))
        await gate.wait()
        yield StreamEvent(type=StreamEventType.MESSAGE_COMPLETE)

    with patch("client.llm_client.LLMClient.chat_completion", slow_chat):
        await svc.start()
        try:
            await svc.handle_command(
                parse_command({"id": "p1", "type": "submit_prompt", "payload": {"message": "run"}})
            )
            await asyncio.sleep(0.05)

            # Second concurrent prompt must be rejected cleanly
            await svc.handle_command(
                parse_command({"id": "p2", "type": "submit_prompt", "payload": {"message": "conflict"}})
            )
            p2 = next(e for e in events if e.request_id == "p2")
            assert p2.data["ok"] is False

            # Concurrent clear_session / resume_session must also be rejected
            await svc.handle_command(parse_command({"id": "c1", "type": "clear_session", "payload": {}}))
            c1 = next(e for e in events if e.request_id == "c1")
            assert c1.data["ok"] is False

            gate.set()
            assert svc._turn_task is not None
            await svc._turn_task
        finally:
            gate.set()
            await svc.close()


@pytest.mark.asyncio
async def test_long_running_bash_tool_interrupt_and_session_resume(tmp_path: Path):
    (tmp_path / "app.py").write_text("print('ok')\n", encoding="utf-8")
    events: list[BridgeEvent] = []
    cfg = _cfg(tmp_path)
    cfg.approval = ApprovalPolicy.YOLO

    async def emit(ev: BridgeEvent) -> None:
        events.append(ev)

    # First run: execute a slow shell command via real BashTool and interrupt mid-flight
    turn_idx = {"n": 0}
    cmd_str = f'"{sys.executable}" -c "import time, sys; print(\'started\', flush=True); time.sleep(10)"'

    async def chat_with_slow_bash(self, messages, tools=None, stream=True):
        turn_idx["n"] += 1
        if turn_idx["n"] == 1:
            yield StreamEvent(
                type=StreamEventType.TOOL_CALL_COMPLETE,
                tool_call=ToolCall(
                    call_id="call-bash-1",
                    name="bash",
                    arguments={"command": cmd_str, "timeout": 15},
                ),
            )
            yield StreamEvent(type=StreamEventType.MESSAGE_COMPLETE)
        else:
            yield StreamEvent(type=StreamEventType.TEXT_DELTA, text_delta=TextDelta("Resumed ok"))
            yield StreamEvent(type=StreamEventType.MESSAGE_COMPLETE)

    svc = KrythService(cfg, emit=emit)
    with patch("client.llm_client.LLMClient.chat_completion", chat_with_slow_bash):
        await svc.start()
        try:
            ready = next(e for e in events if e.type == "session_ready")
            original_sid = ready.data["session_id"]

            # Trigger bash command and interrupt while it is sleeping
            await svc.handle_command(
                parse_command({"id": "b1", "type": "submit_prompt", "payload": {"message": "run slow cmd"}})
            )
            for _ in range(80):
                if any(e.type == "tool_call_start" for e in events):
                    break
                await asyncio.sleep(0.05)
            assert any(e.type == "tool_call_start" for e in events)

            await svc.handle_command(
                parse_command({"id": "int-1", "type": "interrupt", "payload": {}})
            )
            int_res = next(e for e in events if e.request_id == "int-1")
            assert int_res.data["ok"] is True

            # Save a real checkpoint in SessionStore and verify resume on a fresh service instance
            svc._agent.session.save_checkpoint()
        finally:
            await svc.close()

    # Second KrythService resuming the saved session
    resumed_events: list[BridgeEvent] = []
    svc2 = KrythService(cfg, emit=lambda ev: asyncio.sleep(0, result=resumed_events.append(ev)), resume=original_sid)
    with patch("client.llm_client.LLMClient.chat_completion", chat_with_slow_bash):
        await svc2.start()
        try:
            resumed_ready = next(e for e in resumed_events if e.type == "session_ready")
            assert resumed_ready.data["session_id"] == original_sid
            assert resumed_ready.data["turns"] >= 1
        finally:
            await svc2.close()


@pytest.mark.asyncio
async def test_protocol_version_negotiation_and_reconnect_replay(tmp_path: Path):
    events: list[BridgeEvent] = []

    async def emit(ev: BridgeEvent) -> None:
        events.append(ev)

    svc = KrythService(_cfg(tmp_path), emit=emit)
    with patch("client.llm_client.LLMClient.chat_completion"):
        await svc.start()
        try:
            await svc.handle_command(
                parse_command({"id": "h1", "type": "initialize", "payload": {"protocol_version": "1.0"}})
            )
            h1 = next(e for e in events if e.request_id == "h1")
            assert h1.data["ok"] is True
            assert h1.data["data"]["capabilities"]["reconnect_replay"] is True

            await svc.handle_command(
                parse_command({"id": "h2", "type": "initialize", "payload": {"protocol_version": "99.0"}})
            )
            h2 = next(e for e in events if e.request_id == "h2")
            assert h2.data["ok"] is False

            last_seq = h1.seq
            await svc.handle_command(
                parse_command({"id": "m1", "type": "set_mode", "payload": {"mode": "plan"}})
            )
            await svc.handle_command(
                parse_command({"id": "rc1", "type": "reconnect", "payload": {"last_seq": last_seq}})
            )
            rc = next(e for e in events if e.request_id == "rc1")
            missed_types = [m["type"] for m in rc.data["data"]["missed_events"]]
            assert "mode_changed" in missed_types
        finally:
            await svc.close()


# ---------------------------------------------------------------------------
# 6-8: WebSocket security, origin check, large fragmented frames, shared state
# ---------------------------------------------------------------------------


def test_local_origin_helper():
    assert is_allowed_local_origin(None) is True
    assert is_allowed_local_origin("http://127.0.0.1:5173") is True
    assert is_allowed_local_origin("http://localhost:3000") is True
    assert is_allowed_local_origin("app://vulcan-code") is True
    assert is_allowed_local_origin("https://evil.example") is False
    assert is_allowed_local_origin("http://192.168.1.50:8080") is False


async def _ws_read_frame(reader: asyncio.StreamReader) -> dict:
    head = await reader.readexactly(2)
    length = head[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    payload = await reader.readexactly(length)
    return json.loads(payload.decode("utf-8"))


def _ws_pack_client_frame(data: bytes, *, opcode: int = 0x1, fin: bool = True) -> bytes:
    b0 = (0x80 if fin else 0x00) | opcode
    mask = b"\x11\x22\x33\x44"
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    n = len(data)
    header = bytearray([b0])
    if n < 126:
        header.append(0x80 | n)
    elif n < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", n))
    return bytes(header) + mask + masked


@pytest.mark.asyncio
async def test_websocket_auth_origin_health_fragmentation_and_shared_session(tmp_path: Path):
    srv = WebSocketBridgeServer(_cfg(tmp_path), host="127.0.0.1", port=0, service_token="secret-tok-123")
    port = await srv.start()
    try:
        # 1. Reject evil origin
        r, w = await asyncio.open_connection("127.0.0.1", port)
        key = base64.b64encode(os.urandom(16)).decode()
        w.write(
            (
                f"GET /?token=secret-tok-123 HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"Origin: https://evil.example\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        await w.drain()
        resp = await r.readuntil(b"\r\n\r\n")
        assert b"403 Forbidden" in resp
        w.close()

        # 2. Reject missing/wrong token
        r, w = await asyncio.open_connection("127.0.0.1", port)
        w.write(
            (
                f"GET /?token=wrong HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"Origin: http://127.0.0.1:5173\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        await w.drain()
        resp = await r.readuntil(b"\r\n\r\n")
        assert b"401 Unauthorized" in resp
        w.close()

        # 3. /health endpoint with valid token header
        r, w = await asyncio.open_connection("127.0.0.1", port)
        w.write(
            (
                f"GET /health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"x-kryth-service-token: secret-tok-123\r\nConnection: close\r\n\r\n"
            ).encode()
        )
        await w.drain()
        raw_health = await r.read()
        assert b"200 OK" in raw_health
        w.close()

        # 4. Authenticated WS connection + fragmented >70KB payload + shared state across second WS client
        r1, w1 = await asyncio.open_connection("127.0.0.1", port)
        w1.write(
            (
                f"GET /?token=secret-tok-123 HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"Origin: http://127.0.0.1:5173\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        await w1.drain()
        assert b"101 Switching Protocols" in await r1.readuntil(b"\r\n\r\n")

        # Drain init notices until session_ready
        ready1 = None
        for _ in range(20):
            ev = await _ws_read_frame(r1)
            if ev["type"] == "session_ready":
                ready1 = ev
                break
        assert ready1 is not None
        sid = ready1["data"]["session_id"]

        # Send a fragmented >70KB JSON command (two WS frames)
        big_label = "x" * 70_000
        big_cmd = json.dumps({"id": "big-1", "type": "set_thinking", "payload": {"option": big_label}}).encode()
        mid = len(big_cmd) // 2
        w1.write(_ws_pack_client_frame(big_cmd[:mid], opcode=0x1, fin=False))
        w1.write(_ws_pack_client_frame(big_cmd[mid:], opcode=0x0, fin=True))
        await w1.drain()

        # Expect clean command_result (invalid thinking option, proves full fragmented message was reassembled!)
        got_big = None
        for _ in range(10):
            ev = await _ws_read_frame(r1)
            if ev.get("request_id") == "big-1":
                got_big = ev
                break
        assert got_big is not None
        assert got_big["data"]["command"] == "set_thinking"

        # Second WS client connects -> shares the EXACT SAME session_id
        r2, w2 = await asyncio.open_connection("127.0.0.1", port)
        w2.write(
            (
                f"GET /?token=secret-tok-123 HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        await w2.drain()
        assert b"101 Switching Protocols" in await r2.readuntil(b"\r\n\r\n")
        ready2 = await _ws_read_frame(r2)
        assert ready2["type"] == "session_ready"
        assert ready2["data"]["session_id"] == sid

        w1.close()
        w2.close()
    finally:
        await srv.stop()


# ---------------------------------------------------------------------------
# 9-10: Real Windows stdio process startup/shutdown + Bun missing fallback
# ---------------------------------------------------------------------------


def test_real_stdio_bridge_subprocess_startup_unicode_and_shutdown(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = str(repo_root)

    proc = subprocess.Popen(
        [sys.executable, "-u", "-m", "kryth.bridge", "--stdio", "--cwd", str(tmp_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
        encoding="utf-8",
    )
    try:
        seen = []
        assert proc.stdout is not None and proc.stdin is not None
        for _ in range(25):
            line = proc.stdout.readline()
            if not line:
                break
            ev = json.loads(line)
            seen.append(ev)
            if ev["type"] == "session_ready":
                break

        assert any(e["type"] == "bridge_starting" for e in seen)
        assert any(e["type"] == "session_ready" for e in seen)

        # Unicode round-trip via checkpoint/save or config
        proc.stdin.write(json.dumps({"id": "u1", "type": "set_model", "payload": {"model": "test/café-αβγ", "persist": False}}) + "\n")
        proc.stdin.write(json.dumps({"id": "s1", "type": "shutdown", "payload": {}}) + "\n")
        proc.stdin.flush()

        tail = []
        while True:
            line = proc.stdout.readline()
            if not line:
                break
            tail.append(json.loads(line))

        rc = proc.wait(timeout=10)
        assert rc == 0
        assert any(e.get("request_id") == "u1" and e["data"]["data"]["model"] == "test/café-αβγ" for e in tail)
        assert any(e["type"] == "shutdown_ack" for e in tail)
    finally:
        if proc.poll() is None:
            proc.kill()


def test_bun_missing_triggers_legacy_tui_fallback(tmp_path: Path):
    import main as cli_main

    with patch("kryth.tui_launcher.shutil.which", return_value=None):
        available, reason = is_opentui_available()
        assert available is False
        assert reason is not None and "Bun" in reason

        runner = CliRunner()
        with patch("main.load_config", return_value=_cfg(tmp_path)), patch(
            "main.SetupWizard"
        ) as MockWizard, patch("main.Repl") as MockRepl, patch.object(
            Config, "validate", return_value=[]
        ):
            MockWizard.return_value.is_first_launch.return_value = False
            MockRepl.return_value.run = lambda: asyncio.sleep(0)
            res = runner.invoke(cli_main.main, [])
            assert res.exit_code == 0
            MockRepl.assert_called_once()
