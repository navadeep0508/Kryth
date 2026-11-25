"""Phase 3 Backend Compatibility & Security tests for Vulcan Desktop integration."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from unittest.mock import patch

import pytest

from agent.store import SessionMeta, SessionStore
from client.response import StreamEvent, StreamEventType, TextDelta, TokenUsage, ToolCall
from config.config import ApprovalPolicy, Config
from kryth.bridge.protocol import parse_command
from kryth.bridge.server import (
    DISCOVERY_FILENAME,
    LOCK_FILENAME,
    WebSocketBridgeServer,
    describe_bridge_service,
)
from kryth.bridge.service import KrythService


def _cfg(tmp_path: Path) -> Config:
    c = Config(cwd=tmp_path)
    c.model_name = "test/model"
    return c


async def _http_request(
    port: int,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> tuple[int, bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    hdrs = dict(headers or {})
    hdrs.setdefault("Host", f"127.0.0.1:{port}")
    hdrs.setdefault("Connection", "close")
    if body is not None:
        hdrs.setdefault("Content-Length", str(len(body)))
        hdrs.setdefault("Content-Type", "application/json")
    raw = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
    writer.write(raw.encode("ascii") + (body or b""))
    await writer.drain()
    head = await reader.readuntil(b"\r\n\r\n")
    status_line = head.decode("ascii", errors="replace").splitlines()[0]
    status = int(status_line.split(" ", 2)[1])
    rest = await reader.read()
    writer.close()
    return status, rest


def test_describe_flag_returns_metadata_without_starting_agent(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(repo_root)
    proc = subprocess.run(
        [
            sys.executable,
            "-u",
            "-m",
            "kryth.bridge",
            "--describe",
            "--cwd",
            str(tmp_path),
            "--data-root",
            str(tmp_path / "desktop-data"),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=15,
        check=True,
    )
    info = json.loads(proc.stdout.strip())
    assert info["protocolVersion"] == 1
    assert info["serviceName"] == "kryth-bridge"
    assert info["executablePath"] == sys.executable
    assert "-m" in info["executableArgs"] and "kryth.bridge" in info["executableArgs"]
    assert info["discoveryPath"].endswith(DISCOVERY_FILENAME)
    assert info["lockPath"].endswith(LOCK_FILENAME)
    assert "serviceToken" not in info
    assert describe_bridge_service(cwd=tmp_path)["serviceName"] == "kryth-bridge"


@pytest.mark.asyncio
async def test_service_epoch_change_prevents_stale_event_replay_and_paginates_history(tmp_path: Path):
    (tmp_path / "app.py").write_text("print(1)\n", encoding="utf-8")
    events: list = []
    svc1 = KrythService(_cfg(tmp_path), emit=lambda ev: asyncio.sleep(0, result=events.append(ev)))
    with patch("client.llm_client.LLMClient.chat_completion"):
        await svc1.start()
        try:
            ready = next(e for e in events if e.type == "session_ready")
            epoch1 = ready.data["service_epoch"]
            assert isinstance(epoch1, str) and len(epoch1) >= 16

            # Create a long transcript in SessionStore (60 turns -> 120 messages)
            store = svc1._agent.session.store
            saved_sid = "long-session-abc12345"
            meta = SessionMeta(
                session_id=saved_sid,
                cwd=str(tmp_path.resolve()),
                model="test/model",
                title="Long History Session",
                turns=60,
            )
            messages = []
            for i in range(60):
                messages.append({"role": "user", "content": f"Question {i}"})
                messages.append({"role": "assistant", "content": f"Answer {i}"})
            store.save(meta, messages, label="full")

            # Paginate page 1 & page 2
            await svc1.handle_command(
                parse_command(
                    {
                        "id": "pg1",
                        "type": "get_session_history",
                        "payload": {"session_id": saved_sid, "offset": 0, "limit": 50},
                    }
                )
            )
            pg1 = next(e for e in events if e.request_id == "pg1").data["data"]
            assert pg1["total"] == 120
            assert len(pg1["items"]) == 50
            assert pg1["has_more"] is True
            assert pg1["next_offset"] == 50
            assert pg1["service_epoch"] == epoch1

            await svc1.handle_command(
                parse_command(
                    {
                        "id": "pg2",
                        "type": "get_session_history",
                        "payload": {"session_id": saved_sid, "offset": 100, "limit": 50},
                    }
                )
            )
            pg2 = next(e for e in events if e.request_id == "pg2").data["data"]
            assert len(pg2["items"]) == 20
            assert pg2["has_more"] is False
            assert pg2["items"][-1]["content"] == "Answer 59"
        finally:
            await svc1.close()

    # Restarting KrythService produces a NEW service_epoch and tells reconnecting client to rehydrate
    events2: list = []
    svc2 = KrythService(_cfg(tmp_path), emit=lambda ev: asyncio.sleep(0, result=events2.append(ev)))
    with patch("client.llm_client.LLMClient.chat_completion"):
        await svc2.start()
        try:
            ready2 = next(e for e in events2 if e.type == "session_ready")
            epoch2 = ready2.data["service_epoch"]
            assert epoch2 != epoch1

            await svc2.handle_command(
                parse_command(
                    {
                        "id": "rc-old-epoch",
                        "type": "reconnect",
                        "payload": {"last_seq": 1, "service_epoch": epoch1},
                    }
                )
            )
            rc = next(e for e in events2 if e.request_id == "rc-old-epoch").data["data"]
            assert rc["rehydrate_required"] is True
            assert rc["missed_events"] == []
            assert rc["service_epoch"] == epoch2
        finally:
            await svc2.close()


@pytest.mark.asyncio
async def test_typed_diff_and_terminal_attachments_emitted(tmp_path: Path):
    target = tmp_path / "sample.py"
    target.write_text("value = 1\n", encoding="utf-8")
    events: list = []
    cfg = _cfg(tmp_path)
    cfg.approval = ApprovalPolicy.YOLO

    turn_idx = {"n": 0}

    async def fake_chat(self, messages, tools=None, stream=True):
        turn_idx["n"] += 1
        if turn_idx["n"] == 1:
            yield StreamEvent(
                type=StreamEventType.TOOL_CALL_COMPLETE,
                tool_call=ToolCall(
                    call_id="call-edit-1",
                    name="edit",
                    arguments={"path": "sample.py", "old_string": "value = 1", "new_string": "value = 42"},
                ),
            )
            yield StreamEvent(
                type=StreamEventType.TOOL_CALL_COMPLETE,
                tool_call=ToolCall(
                    call_id="call-bash-1",
                    name="bash",
                    arguments={"command": "echo hello-attach"},
                ),
            )
            yield StreamEvent(type=StreamEventType.MESSAGE_COMPLETE)
        else:
            yield StreamEvent(type=StreamEventType.TEXT_DELTA, text_delta=TextDelta("ok"))
            yield StreamEvent(
                type=StreamEventType.MESSAGE_COMPLETE,
                usage=TokenUsage(prompt_tokens=20, completion_tokens=5, total_tokens=25),
            )

    svc = KrythService(cfg, emit=lambda ev: asyncio.sleep(0, result=events.append(ev)))
    with patch("client.llm_client.LLMClient.chat_completion", fake_chat):
        await svc.start()
        try:
            await svc.handle_command(
                parse_command({"id": "t1", "type": "submit_prompt", "payload": {"message": "edit and run"}})
            )
            assert svc._turn_task is not None
            await svc._turn_task

            edit_ev = next(
                e for e in events if e.type == "tool_call_complete" and e.data["name"] == "edit"
            )
            diff_atts = [a for a in edit_ev.data["attachments"] if a["type"] == "file_diff"]
            assert len(diff_atts) == 1
            assert diff_atts[0]["additions"] >= 1 and diff_atts[0]["deletions"] >= 1

            bash_ev = next(
                e for e in events if e.type == "tool_call_complete" and e.data["name"] == "bash"
            )
            term_atts = [a for a in bash_ev.data["attachments"] if a["type"] == "terminal_output"]
            assert len(term_atts) == 1
            assert "hello-attach" in term_atts[0]["output"]
            assert term_atts[0]["exit_code"] == 0
        finally:
            await svc.close()


@pytest.mark.asyncio
async def test_http_rpc_health_discovery_lock_and_stale_recovery(tmp_path: Path):
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    data_root = tmp_path / "desktop-data"
    data_root.mkdir(parents=True, exist_ok=True)
    # Seed stale lock with definitely dead PID to verify automatic stale recovery
    (data_root / LOCK_FILENAME).write_text(json.dumps({"pid": 99999999}), encoding="utf-8")
    (data_root / DISCOVERY_FILENAME).write_text(json.dumps({"pid": 99999999, "port": 1}), encoding="utf-8")

    srv = WebSocketBridgeServer(
        _cfg(tmp_path),
        host="127.0.0.1",
        port=0,
        data_root=data_root,
        eager_init=True,
    )
    with patch("client.llm_client.LLMClient.chat_completion"):
        port = await srv.start()
        try:
            # Verify discovery & lock files exist and discovery contains token (with non-world perms)
            disc_path = data_root / DISCOVERY_FILENAME
            assert disc_path.is_file()
            assert (data_root / LOCK_FILENAME).is_file()
            if os.name != "nt":
                assert (stat.S_IMODE(disc_path.stat().st_mode) & 0o077) == 0
            disc = json.loads(disc_path.read_text(encoding="utf-8"))
            assert disc["pid"] == os.getpid()
            assert disc["serviceToken"] == srv.service_token
            assert disc["serviceEpoch"] == srv.service_epoch

            # Unauthenticated /health & /rpc rejected cleanly (401)
            st, _ = await _http_request(port, "GET", "/health")
            assert st == 401
            st, _ = await _http_request(port, "POST", "/rpc", body=b'{"method":"startup.snapshot"}')
            assert st == 401

            # Authenticated /health returns PID, startedAt, protocol, serviceEpoch (no token leak)
            auth = {"x-kryth-service-token": srv.service_token}
            st, body = await _http_request(port, "GET", "/health", headers=auth)
            assert st == 200
            health = json.loads(body.decode("utf-8"))
            assert health["pid"] == os.getpid()
            assert health["protocol"] == "1.0"
            assert health["serviceEpoch"] == srv.service_epoch
            assert "serviceToken" not in health

            # Static WebUI dist bundle serves compiled HTML cleanly if built
            from kryth.bridge.server import default_webui_dist

            dist_dir = default_webui_dist()
            if dist_dir is not None:
                srv.webui_dist = dist_dir
                st_ui, ui_body = await _http_request(port, "GET", "/")
                assert st_ui == 200
                assert b"<div id=\"root\">" in ui_body or b"<!doctype html>" in ui_body.lower()

            # Poll startup.snapshot via POST /rpc until ready
            ready_snap = None
            for _ in range(100):
                st, body = await _http_request(
                    port,
                    "POST",
                    "/rpc",
                    headers=auth,
                    body=json.dumps({"id": "s1", "method": "startup.snapshot"}).encode("utf-8"),
                )
                assert st == 200
                env = json.loads(body.decode("utf-8"))
                if env["ok"] and env["result"]["ready"]:
                    ready_snap = env["result"]
                    break
                await asyncio.sleep(0.05)
            assert ready_snap is not None
            assert ready_snap["serviceEpoch"] == srv.service_epoch

            # POST /rpc rejects oversized Content-Length cleanly with 413
            st, _ = await _http_request(
                port,
                "POST",
                "/rpc",
                headers={**auth, "Content-Length": str(10 * 1024 * 1024)},
                body=b"{}",
            )
            assert st == 413

            # Route real KRYTH command via POST /rpc
            st, body = await _http_request(
                port,
                "POST",
                "/rpc",
                headers=auth,
                body=json.dumps({"id": "c1", "method": "get_config", "params": {}}).encode("utf-8"),
            )
            assert st == 200
            cfg_env = json.loads(body.decode("utf-8"))
            assert cfg_env["ok"] is True
            assert cfg_env["result"]["model"] == "test/model"
        finally:
            await srv.stop()

    # Discovery and lock files removed cleanly on shutdown
    assert not (data_root / DISCOVERY_FILENAME).exists()
    assert not (data_root / LOCK_FILENAME).exists()


@pytest.mark.asyncio
async def test_desktop_http_rpc_shared_session_approvals_and_concurrency_protection(tmp_path: Path):
    """Phase 5 #6, #7, #8: approvals reach real ApprovalManager, CLI & Desktop share sessions, concurrent turns blocked."""
    (tmp_path / "target.py").write_text("x = 1\n", encoding="utf-8")
    data_root = tmp_path / "desktop-data"
    cfg = _cfg(tmp_path)
    cfg.approval = ApprovalPolicy.ON_REQUEST

    # Simulate a session already saved by CLI in SessionStore
    cli_store = SessionStore(cfg.sessions_dir if hasattr(cfg, "sessions_dir") else None)
    cli_sid = "cli-shared-session-001"
    cli_store.save(
        SessionMeta(
            session_id=cli_sid,
            cwd=str(tmp_path.resolve()),
            model="test/model",
            title="Created in CLI",
            turns=1,
        ),
        [
            {"role": "user", "content": "From CLI"},
            {"role": "assistant", "content": "Reply in CLI"},
        ],
        label="cli-turn",
    )

    gate = asyncio.Event()
    turn_idx = {"n": 0}

    async def gated_approval_chat(self, messages, tools=None, stream=True):
        turn_idx["n"] += 1
        if turn_idx["n"] == 1:
            yield StreamEvent(
                type=StreamEventType.TOOL_CALL_COMPLETE,
                tool_call=ToolCall(
                    call_id="call-write-apr",
                    name="write",
                    arguments={"path": "created_by_desktop.txt", "content": "hi\n"},
                ),
            )
            yield StreamEvent(type=StreamEventType.MESSAGE_COMPLETE)
        else:
            await gate.wait()
            yield StreamEvent(type=StreamEventType.TEXT_DELTA, text_delta=TextDelta("done"))
            yield StreamEvent(
                type=StreamEventType.MESSAGE_COMPLETE,
                usage=TokenUsage(prompt_tokens=15, completion_tokens=5, total_tokens=20),
            )

    srv = WebSocketBridgeServer(
        cfg,
        host="127.0.0.1",
        port=0,
        data_root=data_root,
        eager_init=True,
    )
    with patch("client.llm_client.LLMClient.chat_completion", gated_approval_chat):
        port = await srv.start()
        auth = {"x-kryth-service-token": srv.service_token}
        try:
            # Wait for ready
            for _ in range(100):
                st, b = await _http_request(port, "GET", "/health", headers=auth)
                if st == 200 and json.loads(b)["status"] == "ready":
                    break
                await asyncio.sleep(0.05)

            # Phase 5 #7: Desktop lists and resumes CLI-created session cleanly
            st, b = await _http_request(
                port,
                "POST",
                "/rpc",
                headers=auth,
                body=json.dumps({"id": "ls1", "method": "list_sessions", "params": {"all": False}}).encode(),
            )
            assert st == 200
            sessions = json.loads(b)["result"]["sessions"]
            assert any(s["session_id"] == cli_sid for s in sessions)

            st, b = await _http_request(
                port,
                "POST",
                "/rpc",
                headers=auth,
                body=json.dumps({"id": "res1", "method": "resume_session", "params": {"session_id": cli_sid}}).encode(),
            )
            assert st == 200 and json.loads(b)["ok"] is True

            # Phase 5 #6: Submit prompt triggers ApprovalManager gating -> respond allow_once via HTTP RPC
            st, _ = await _http_request(
                port,
                "POST",
                "/rpc",
                headers=auth,
                body=json.dumps({"id": "p1", "method": "submit_prompt", "params": {"message": "run echo"}}).encode(),
            )
            assert st == 200

            pending_id = None
            for _ in range(80):
                _, sb = await _http_request(
                    port,
                    "POST",
                    "/rpc",
                    headers=auth,
                    body=json.dumps({"id": "st1", "method": "get_state", "params": {}}).encode(),
                )
                pa = json.loads(sb)["result"].get("pending_approval")
                if pa:
                    pending_id = pa["request_id"]
                    break
                await asyncio.sleep(0.05)
            assert pending_id is not None

            # Approve once via HTTP RPC -> reaches real ApprovalManager future
            st, ab = await _http_request(
                port,
                "POST",
                "/rpc",
                headers=auth,
                body=json.dumps(
                    {
                        "id": "ap1",
                        "method": "approval_response",
                        "params": {"request_id": pending_id, "action": "allow_once"},
                    }
                ).encode(),
            )
            assert st == 200 and json.loads(ab)["ok"] is True

            # Phase 5 #8: While second turn blocks on gate, concurrent submit_prompt from another client fails cleanly
            await asyncio.sleep(0.05)
            st, cb = await _http_request(
                port,
                "POST",
                "/rpc",
                headers=auth,
                body=json.dumps({"id": "p2", "method": "submit_prompt", "params": {"message": "concurrent"}}).encode(),
            )
            assert st == 200 and json.loads(cb)["ok"] is False

            gate.set()
            if srv._service and srv._service._turn_task:
                await srv._service._turn_task
        finally:
            gate.set()
            await srv.stop()
            cli_store.delete(cli_sid)
