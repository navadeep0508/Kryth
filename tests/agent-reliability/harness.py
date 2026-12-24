"""KRYTH Phase 3 Real Agent Reliability Test Harness.

Launches the actual packaged `kryth-bridge-x86_64-pc-windows-msvc.exe` in an
isolated temporary workspace and data-root, authenticates over WebSocket,
submits real prompts, captures every backend lifecycle/tool event, and scores
each test against independent filesystem/process assertions.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import time
import uuid
from typing import Any, Callable


REPO_ROOT = Path(__file__).resolve().parents[2]
SIDECAR_EXE = (
    REPO_ROOT
    / "apps"
    / "desktop"
    / "src-tauri"
    / "binaries"
    / "kryth-bridge-x86_64-pc-windows-msvc.exe"
)
RESULTS_DIR = REPO_ROOT / "artifacts" / "phase-3" / "traces"

_SECRET_RE = re.compile(r"(nvapi-[A-Za-z0-9_-]{8,}|sk-[A-Za-z0-9_-]{12,})")


def redact_secrets(text: str) -> str:
    return _SECRET_RE.sub("[REDACTED_KEY]", text)


class _AsyncWSClient:
    """Minimal stdlib asyncio RFC 6455 WebSocket client for loopback bridge."""

    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None

    async def connect(self, timeout: float = 10.0) -> None:
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), timeout=timeout
        )
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET /ws HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.writer.write(req.encode("ascii"))
        await self.writer.drain()
        header_bytes = await asyncio.wait_for(
            self.reader.readuntil(b"\r\n\r\n"), timeout=timeout
        )
        if b"101" not in header_bytes.split(b"\r\n", 1)[0]:
            raise RuntimeError(f"WebSocket handshake failed: {header_bytes!r}")

    async def send_text(self, text: str) -> None:
        assert self.writer is not None
        payload = text.encode("utf-8")
        mask = os.urandom(4)
        header = bytearray([0x81])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(n.to_bytes(2, "big"))
        else:
            header.append(0x80 | 127)
            header.extend(n.to_bytes(8, "big"))
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.writer.write(bytes(header) + masked)
        await self.writer.drain()

    async def recv_text(self, timeout: float = 120.0) -> str | None:
        assert self.reader is not None and self.writer is not None
        chunks: list[bytes] = []
        while True:
            head = await asyncio.wait_for(self.reader.readexactly(2), timeout=timeout)
            fin = bool(head[0] & 0x80)
            opcode = head[0] & 0x0F
            masked = bool(head[1] & 0x80)
            length = head[1] & 0x7F
            if length == 126:
                length = int.from_bytes(await self.reader.readexactly(2), "big")
            elif length == 127:
                length = int.from_bytes(await self.reader.readexactly(8), "big")
            mask_key = await self.reader.readexactly(4) if masked else b""
            data = await self.reader.readexactly(length) if length else b""
            if masked:
                data = bytes(b ^ mask_key[i % 4] for i, b in enumerate(data))
            if opcode == 0x8:  # close
                return None
            if opcode == 0x9:  # ping -> pong
                pong = bytearray([0x8A, 0x80 | len(data)]) + os.urandom(4)
                self.writer.write(bytes(pong))
                await self.writer.drain()
                continue
            if opcode == 0xA:  # pong
                continue
            chunks.append(data)
            if fin:
                return b"".join(chunks).decode("utf-8", errors="replace")

    async def close(self) -> None:
        if self.writer is not None:
            try:
                self.writer.close()
                await self.writer.wait_closed()
            except Exception:
                pass


@dataclass
class BridgeSession:
    cwd: Path
    data_root: Path
    proc: subprocess.Popen[bytes] | None = None
    ws: _AsyncWSClient | None = None
    port: int = 0
    token: str = ""
    session_id: str = ""
    provider: str = ""
    model: str = ""
    _event_queue: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)
    _reader_task: asyncio.Task[None] | None = None

    async def start(self, timeout: float = 25.0) -> None:
        self.cwd.mkdir(parents=True, exist_ok=True)
        self.data_root.mkdir(parents=True, exist_ok=True)
        discovery = self.data_root / "bridge.discovery.json"
        if discovery.exists():
            discovery.unlink()

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(
            [
                str(SIDECAR_EXE),
                "--ws",
                "--host",
                "127.0.0.1",
                "--port",
                "0",
                "--cwd",
                str(self.cwd),
                "--data-root",
                str(self.data_root),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                err = (self.proc.stderr.read() if self.proc.stderr else b"").decode(
                    "utf-8", errors="replace"
                )
                raise RuntimeError(f"Sidecar exited early ({self.proc.returncode}): {err}")
            if discovery.exists():
                try:
                    info = json.loads(discovery.read_text(encoding="utf-8"))
                    if info.get("status") == "ready" and info.get("port") and info.get("serviceToken"):
                        self.port = int(info["port"])
                        self.token = str(info["serviceToken"])
                        break
                except Exception:
                    pass
            await asyncio.sleep(0.15)
        if not self.port:
            raise TimeoutError("Timed out waiting for packaged kryth-bridge discovery ready")

        self.ws = _AsyncWSClient("127.0.0.1", self.port)
        await self.ws.connect()
        await self.ws.send_text(json.dumps({"token": self.token}))
        self._reader_task = asyncio.create_task(self._read_loop())

        # Drain initial session_ready or call initialize
        res = await self.send_command("initialize", {"protocol_version": "1.0"})
        data = res.get("data") or {}
        self.session_id = str(data.get("session_id") or "")
        self.provider = str(data.get("provider") or "")
        self.model = str(data.get("model") or "")

    async def _read_loop(self) -> None:
        assert self.ws is not None
        try:
            while True:
                raw = await self.ws.recv_text(timeout=300.0)
                if raw is None:
                    break
                try:
                    ev = json.loads(raw)
                    await self._event_queue.put(ev)
                except Exception:
                    pass
        except Exception:
            pass

    async def send_command(
        self, cmd_type: str, payload: dict[str, Any] | None = None, timeout: float = 20.0
    ) -> dict[str, Any]:
        assert self.ws is not None
        rid = uuid.uuid4().hex[:10]
        await self.ws.send_text(
            json.dumps({"id": rid, "type": cmd_type, "payload": payload or {}})
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            ev = await asyncio.wait_for(
                self._event_queue.get(), timeout=max(0.1, deadline - time.monotonic())
            )
            if ev.get("request_id") == rid and ev.get("type") in {
                "command_result",
                "state_snapshot",
                "error",
            }:
                return ev
        raise TimeoutError(f"Timed out waiting for command_result for {cmd_type}")

    async def run_prompt(
        self,
        test_id: str,
        prompt: str,
        *,
        timeout: float = 150.0,
        auto_approve: bool = True,
        new_session: bool = False,
    ) -> dict[str, Any]:
        if new_session:
            try:
                await self.send_command("clear_session", {}, timeout=10.0)
            except Exception:
                await self.stop()
                await self.start()
        # Drain stale events
        while not self._event_queue.empty():
            self._event_queue.get_nowait()

        t0 = time.perf_counter()
        rid = uuid.uuid4().hex[:10]
        assert self.ws is not None
        await self.ws.send_text(
            json.dumps({"id": rid, "type": "submit_prompt", "payload": {"message": prompt}})
        )

        agent_start_ms: float | None = None
        first_token_ms: float | None = None
        agent_done_ms: float | None = None
        text_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        tool_results: list[dict[str, Any]] = []
        errors: list[str] = []
        approvals: list[dict[str, Any]] = []
        final_status = "timeout"

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                ev = await asyncio.wait_for(
                    self._event_queue.get(), timeout=max(0.1, deadline - time.monotonic())
                )
            except asyncio.TimeoutError:
                break
            etype = ev.get("type")
            data = ev.get("data") or {}
            elapsed = round((time.perf_counter() - t0) * 1000, 1)

            if etype == "agent_start":
                if agent_start_ms is None:
                    agent_start_ms = elapsed
            elif etype == "text_delta":
                delta = str(data.get("content") or data.get("delta") or data.get("text") or "")
                if delta:
                    if first_token_ms is None:
                        first_token_ms = elapsed
                    text_parts.append(delta)
            elif etype == "tool_call_start":
                tool_calls.append(
                    {
                        "call_id": data.get("call_id"),
                        "name": data.get("name"),
                        "arguments": data.get("arguments"),
                        "at_ms": elapsed,
                    }
                )
            elif etype == "tool_call_complete":
                tool_results.append(
                    {
                        "call_id": data.get("call_id"),
                        "name": data.get("name"),
                        "success": data.get("success", True),
                        "error": redact_secrets(str(data.get("error") or "")),
                        "output_preview": redact_secrets(str(data.get("output") or ""))[:400],
                        "at_ms": elapsed,
                    }
                )
            elif etype == "approval_request":
                approvals.append(data)
                if auto_approve and data.get("approval_id"):
                    await self.ws.send_text(
                        json.dumps(
                            {
                                "id": uuid.uuid4().hex[:10],
                                "type": "approval_response",
                                "payload": {
                                    "approval_id": data["approval_id"],
                                    "approved": True,
                                },
                            }
                        )
                    )
            elif etype == "error":
                errors.append(redact_secrets(str(data.get("message") or data)))
            elif etype == "agent_end":
                agent_done_ms = elapsed
                final_status = str(data.get("execution_status") or "completed")
                break

        if final_status == "timeout":
            try:
                await self.send_command("agent_cancel", {}, timeout=5.0)
                drain_end = time.monotonic() + 15.0
                while time.monotonic() < drain_end:
                    try:
                        ev = await asyncio.wait_for(self._event_queue.get(), timeout=1.0)
                        if ev.get("type") == "agent_end":
                            break
                    except asyncio.TimeoutError:
                        continue
            except Exception:
                pass

        # Detect duplicate consecutive tool calls with identical name+args
        seen = set()
        duplicates = []
        for tc in tool_calls:
            sig = (tc.get("name"), json.dumps(tc.get("arguments"), sort_keys=True, default=str))
            if sig in seen:
                duplicates.append(tc.get("name"))
            seen.add(sig)

        return {
            "test_id": test_id,
            "prompt": redact_secrets(prompt),
            "session_id": self.session_id,
            "trace_id": rid,
            "provider": self.provider,
            "model": self.model,
            "agent_start_ms": agent_start_ms,
            "first_token_ms": first_token_ms,
            "agent_done_ms": agent_done_ms,
            "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            "tool_calls": tool_calls,
            "tool_results": tool_results,
            "duplicate_tool_calls": duplicates,
            "approvals": approvals,
            "errors": errors,
            "final_status": final_status,
            "final_text": redact_secrets("".join(text_parts)),
        }

    async def stop(self) -> None:
        if self._reader_task:
            self._reader_task.cancel()
        if self.ws:
            await self.ws.close()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
