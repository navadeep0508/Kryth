"""Regression tests for Phase 1 process detachment and non-blocking terminal startup."""

from __future__ import annotations

import asyncio
import socket
import sys
import time
from pathlib import Path

import pytest

from config.config import Config
from tools.base import ToolInvocation
from tools.core.persistent_terminal import TerminalStatus, get_terminal_manager
from tools.core.terminal import TerminalStartTool


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.mark.asyncio
async def test_terminal_start_detaches_quickly_on_quiet_server(tmp_path: Path):
    cfg = Config(cwd=tmp_path)
    tool = TerminalStartTool(cfg)
    manager = get_terminal_manager()
    name = "phase1-quiet-server"

    existing = manager.get(name)
    if existing:
        await existing.stop()
        manager.remove(name)

    exe = f'"{sys.executable}"' if " " in sys.executable else sys.executable
    cmd = f"{exe} -c \"import time; time.sleep(15)\""
    started = time.monotonic()
    try:
        res = await tool.execute(
            ToolInvocation(
                params={"command": cmd, "name": name, "startup_timeout": 30.0},
                cwd=tmp_path,
            )
        )
        elapsed = time.monotonic() - started
        assert res.success, res.error
        assert elapsed < 3.0, f"terminal_start blocked too long ({elapsed:.2f}s)"
        assert res.metadata["status"] == TerminalStatus.RUNNING.value
        assert res.metadata["is_alive"] is True
    finally:
        term = manager.get(name)
        if term:
            await term.stop(timeout=3.0)
            manager.remove(name)


@pytest.mark.asyncio
async def test_terminal_start_detects_listening_port_without_banner(tmp_path: Path):
    cfg = Config(cwd=tmp_path)
    tool = TerminalStartTool(cfg)
    manager = get_terminal_manager()
    name = "phase1-silent-socket"
    port = _free_port()

    existing = manager.get(name)
    if existing:
        await existing.stop()
        manager.remove(name)

    # Server binds and listens silently (no stdout banner) with --port flag.
    server_script = tmp_path / "silent_srv.py"
    server_script.write_text(
        "import socket, sys, time\n"
        f"s = socket.socket()\n"
        f"s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
        f"s.bind(('127.0.0.1', {port}))\n"
        "s.listen(5)\n"
        "time.sleep(15)\n",
        encoding="utf-8",
    )
    exe = f'"{sys.executable}"' if " " in sys.executable else sys.executable
    script_arg = f'"{server_script}"' if " " in str(server_script) else str(server_script)
    cmd = f"{exe} {script_arg} --port {port}"
    started = time.monotonic()
    try:
        res = await tool.execute(
            ToolInvocation(
                params={"command": cmd, "name": name, "startup_timeout": 30.0},
                cwd=tmp_path,
            )
        )
        elapsed = time.monotonic() - started
        assert res.success, res.error
        assert elapsed < 3.0, f"terminal_start took {elapsed:.2f}s waiting on silent port"
        assert res.metadata["status"] == TerminalStatus.RUNNING.value
        assert port in res.metadata["ports"]
    finally:
        term = manager.get(name)
        if term:
            await term.stop(timeout=3.0)
            assert term.status == TerminalStatus.STOPPED
            assert term.is_alive() is False
            manager.remove(name)
