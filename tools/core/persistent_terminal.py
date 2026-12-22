"""
KRYTH Persistent Terminal Manager.

Manages long-running terminal sessions for development servers and other
persistent processes. Each service gets its own managed terminal with
live output streaming, PID tracking, exit status, port detection, restart,
and stop functionality. Process-tree termination ensures no orphaned
processes are left behind.

Terminal sessions stay alive when switching between TUI screens.
"""

from __future__ import annotations

import asyncio
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class TerminalStatus(str, Enum):
    IDLE = "idle"
    STARTING = "starting"
    RUNNING = "running"
    WAITING_FOR_INPUT = "waiting_for_input"
    EXITED = "exited"
    FAILED = "failed"
    STOPPING = "stopping"
    STOPPED = "stopped"
    ERROR = "error"


# Patterns that indicate a development server has started successfully.
_STARTUP_SUCCESS_PATTERNS = [
    r"uvicorn running on",
    r"application startup complete",
    r"started server process",
    r"serving on",
    r"http://127\.0\.0\.1:",
    r"http://0\.0\.0\.0:",
    r"http://localhost:",
    r"dev server running",
    r"vite v\d",
    r"next dev",
    r"ready in",
    r"listening on",
    r"port \d+",
    r":\d+\s",
]

# Patterns to extract port numbers from output.
_PORT_PATTERNS = [
    r":(\d{4,5})\s",                          # :8000 followed by space
    r"port\s+(\d{4,5})",                      # port 8000
    r"127\.0\.0\.1:(\d{4,5})",                # 127.0.0.1:8000
    r"0\.0\.0\.0:(\d{4,5})",                  # 0.0.0.0:8000
    r"localhost:(\d{4,5})",                   # localhost:8000
]


@dataclass
class TerminalSession:
    """A single managed terminal session."""

    name: str
    command: str
    cwd: Path
    shell_type: str
    session_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    status: TerminalStatus = TerminalStatus.IDLE
    pid: int | None = None
    exit_code: int | None = None
    started_at: float | None = None
    stopped_at: float | None = None
    output: list[str] = field(default_factory=list)
    ports: list[int] = field(default_factory=list)
    process: Any | None = None  # asyncio.subprocess.Process
    restart_count: int = 0
    max_restarts: int = 3
    auto_restart: bool = False
    startup_timeout: float = 30.0  # seconds to wait for startup evidence
    detach: bool = True


class PersistentTerminal:
    """A single persistent terminal session."""

    def __init__(self, session: TerminalSession) -> None:
        self.session = session
        self._read_task: Any | None = None
        self._output_callbacks: list[Any] = []
        self._startup_monitor: Any | None = None

    @property
    def name(self) -> str:
        return self.session.name

    @property
    def session_id(self) -> str:
        return self.session.session_id

    @property
    def status(self) -> TerminalStatus:
        return self.session.status

    @property
    def pid(self) -> int | None:
        return self.session.pid

    @property
    def exit_code(self) -> int | None:
        return self.session.exit_code

    @property
    def output(self) -> list[str]:
        return list(self.session.output)

    @property
    def ports(self) -> list[int]:
        return list(self.session.ports)

    @property
    def startup_timeout(self) -> float:
        return self.session.startup_timeout

    def add_output_callback(self, callback: Any) -> None:
        """Register a callback called with each new output line."""
        self._output_callbacks.append(callback)

    def _check_startup_success(self, text: str) -> bool:
        """Check if output text contains evidence of successful startup."""
        lowered = text.lower()
        for pattern in _STARTUP_SUCCESS_PATTERNS:
            if re.search(pattern, lowered):
                return True
        return False

    def _extract_ports(self, text: str) -> list[int]:
        """Extract port numbers from output text."""
        ports: list[int] = []
        for pattern in _PORT_PATTERNS:
            for match in re.finditer(pattern, text):
                try:
                    port = int(match.group(1))
                    if 1024 <= port <= 65535 and port not in ports:
                        ports.append(port)
                except (IndexError, ValueError):
                    continue
        return ports

    def _extract_command_ports(self) -> list[int]:
        """Extract explicit port flags or server ports from the launch command."""
        cmd = self.session.command or ""
        ports: list[int] = []
        patterns = (
            r"(?:--port|-p)\s*[=\s]?\s*(\d{4,5})\b",
            r"http\.server\s+(\d{4,5})\b",
            r":(\d{4,5})(?:/|\s|$)",
        )
        for pattern in patterns:
            for match in re.finditer(pattern, cmd):
                try:
                    port = int(match.group(1))
                    if 1024 <= port <= 65535 and port not in ports:
                        ports.append(port)
                except (IndexError, ValueError):
                    continue
        return ports

    async def _is_port_listening(self, port: int) -> bool:
        """Non-blocking loopback check to detect whether a spawned server is listening."""
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", port),
                timeout=0.05,
            )
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=0.05)
            except Exception:
                pass
            return True
        except Exception:
            return False

    def _record_port(self, port: int) -> None:
        if 1024 <= port <= 65535 and port not in self.session.ports:
            self.session.ports.append(port)

    @staticmethod
    def _count_lines(chunks: list[str]) -> int:
        total = sum(c.count("\n") for c in chunks)
        if chunks and not chunks[-1].endswith("\n"):
            total += 1
        return total

    def _trim_output_to_lines(self, max_lines: int = 500) -> None:
        """Retain at most *max_lines* lines across buffered output chunks."""
        output = self.session.output
        # Drop oldest chunks until within budget (keep at least one chunk).
        while len(output) > 1 and self._count_lines(output) > max_lines:
            output.pop(0)
        # If the remaining (single) chunk still exceeds the budget, keep its tail.
        if output and self._count_lines(output) > max_lines:
            kept = output[-1].splitlines(keepends=True)[-max_lines:]
            output[-1] = "".join(kept)
            # If it was the only chunk and we replaced in place above, ensure list
            if len(output) == 1:
                pass

    async def start(
        self,
        command: str | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        wait_for_startup: bool = True,
    ) -> bool:
        """Start the persistent process.

        If *wait_for_startup* is True, performs a brief non-blocking readiness
        check for early exit, startup log evidence, or a listening port and then
        detaches immediately so background servers never block the caller.
        """
        if self.session.status == TerminalStatus.RUNNING:
            return True

        cmd = command or self.session.command
        work_dir = cwd or self.session.cwd
        shell_env = os.environ.copy()
        shell_env.setdefault("PYTHONUNBUFFERED", "1")
        if env:
            shell_env.update(env)

        self.session.status = TerminalStatus.STARTING
        self.session.started_at = time.monotonic()
        self.session.output = []
        self.session.ports = []

        try:
            from tools.core.shells import select_shell

            shell = select_shell(preferred=self.session.shell_type)
            args = shell.build_command(cmd, work_dir)
            process_options: dict[str, Any] = {
                "stdout": asyncio.subprocess.PIPE,
                "stderr": asyncio.subprocess.STDOUT,
                "stdin": asyncio.subprocess.PIPE,
                "cwd": work_dir,
                "env": shell_env,
            }
            if sys.platform == "win32":
                # CREATE_NO_WINDOW keeps the child headless so persistent
                # terminals do not flash a console window per session.
                process_options["creationflags"] = (
                    getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    | getattr(subprocess, "CREATE_NO_WINDOW", 0)
                )
            else:
                process_options["start_new_session"] = True
            process = await asyncio.create_subprocess_exec(*args, **process_options)

            self.session.process = process
            self.session.pid = process.pid
            self.session.stopped_at = None
            self.session.exit_code = None

            # Start reading output.
            self._read_task = asyncio.create_task(self._read_output(process.stdout))

            if wait_for_startup:
                # Wait only a brief non-blocking probe window for crash/banner/port,
                # then detach immediately so background servers never stall callers.
                command_ports = self._extract_command_ports()
                probe_budget = (
                    min(float(self.session.startup_timeout), 1.8 if command_ports else 0.75)
                    if self.session.detach
                    else min(float(self.session.startup_timeout), 5.0)
                )
                try:
                    await asyncio.wait_for(
                        self._wait_for_startup(probe_budget=probe_budget),
                        timeout=max(0.1, probe_budget + 0.25),
                    )
                except asyncio.TimeoutError:
                    # Process is still alive without explicit startup output — detach as RUNNING.
                    if self.session.status == TerminalStatus.STARTING:
                        self.session.status = TerminalStatus.RUNNING
            else:
                if self.session.status == TerminalStatus.STARTING:
                    self.session.status = TerminalStatus.RUNNING

            if self.session.status in (TerminalStatus.FAILED, TerminalStatus.ERROR):
                return False
            return True

        except Exception as e:
            self.session.status = TerminalStatus.ERROR
            self.session.output.append(f"Error starting: {e}")
            return False

    async def _wait_for_startup(self, probe_budget: float | None = None) -> None:
        """Probe briefly until startup evidence / listening port appears, or detach."""
        command_ports = self._extract_command_ports()
        default_budget = (
            min(float(self.session.startup_timeout), 1.8 if command_ports else 0.75)
            if self.session.detach
            else min(float(self.session.startup_timeout), 5.0)
        )
        budget = probe_budget if probe_budget is not None else default_budget
        _grace_deadline = time.monotonic() + max(0.05, budget)
        while self.session.status == TerminalStatus.STARTING:
            # Check if process has exited prematurely.
            if self.session.process and self.session.process.returncode is not None:
                code = self.session.process.returncode
                self.session.exit_code = code
                self.session.status = TerminalStatus.EXITED if code == 0 else TerminalStatus.FAILED
                return

            # Check recent output for startup evidence or port banners.
            recent = "".join(self.session.output[-10:]) if self.session.output else ""
            extracted = self._extract_ports(recent) if recent else []
            for port in extracted:
                self._record_port(port)
            if self._check_startup_success(recent):
                self.session.status = TerminalStatus.RUNNING
                return

            # Check whether any hinted/command port is already accepting connections.
            for port in command_ports:
                if await self._is_port_listening(port):
                    self._record_port(port)
                    self.session.status = TerminalStatus.RUNNING
                    return

            # Return cleanly once the brief probe window elapses while still alive.
            if time.monotonic() >= _grace_deadline:
                if self.session.process is None or self.session.process.returncode is None:
                    self.session.status = TerminalStatus.RUNNING
                return

            await asyncio.sleep(0.05)

    async def _read_output(self, stream: Any) -> None:
        """Read output from the process stream."""
        import codecs
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            while True:
                data = await stream.read(8192)
                if not data:
                    break
                text = decoder.decode(data)
                if text:
                    # Cap stored output to 500 lines (not chunks) to avoid
                    # unbounded memory growth and huge payloads.
                    self.session.output.append(text)
                    self._trim_output_to_lines(500)

                    # Check for startup evidence while streaming.
                    new_ports = self._extract_ports(text)
                    for p in new_ports:
                        self._record_port(p)
                    if self.session.status == TerminalStatus.STARTING:
                        if self._check_startup_success(text):
                            self.session.status = TerminalStatus.RUNNING

                    for cb in self._output_callbacks:
                        try:
                            cb(text)
                        except Exception:
                            pass

            # Stream ended — wait for process exit code so EXITED vs FAILED is accurate.
            code: int | None = None
            if self.session.process:
                try:
                    code = await asyncio.wait_for(self.session.process.wait(), timeout=2.0)
                except Exception:
                    code = self.session.process.returncode
                self.session.exit_code = code
            if self.session.status in (TerminalStatus.STARTING, TerminalStatus.RUNNING):
                if code is not None and code != 0:
                    self.session.status = TerminalStatus.FAILED
                else:
                    self.session.status = TerminalStatus.EXITED
        except Exception:
            if self.session.status in (TerminalStatus.STARTING, TerminalStatus.RUNNING):
                self.session.status = TerminalStatus.FAILED
        finally:
            tail = decoder.decode(b"", final=True)
            if tail:
                self.session.output.append(tail)
                self._trim_output_to_lines(500)
                for cb in self._output_callbacks:
                    try:
                        cb(tail)
                    except Exception:
                        pass

    async def _kill_process_tree_win32(self, pid: int) -> bool:
        """Terminate a Windows process and all child processes without flashing a console."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "taskkill",
                "/F",
                "/T",
                "/PID",
                str(pid),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                stdin=asyncio.subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            await asyncio.wait_for(proc.wait(), timeout=3.0)
            return proc.returncode == 0
        except Exception:
            return False

    async def stop(self, timeout: float = 10.0) -> bool:
        """Stop the persistent process and its process tree."""
        if self.session.status in (TerminalStatus.STOPPED, TerminalStatus.IDLE, TerminalStatus.EXITED, TerminalStatus.FAILED):
            return True

        self.session.status = TerminalStatus.STOPPING

        process = self.session.process
        if process:
            killed_tree = False
            if sys.platform == "win32" and process.returncode is None and process.pid:
                killed_tree = await self._kill_process_tree_win32(process.pid)
            if not killed_tree and process.returncode is None:
                try:
                    if sys.platform == "win32":
                        process.terminate()
                    else:
                        os.killpg(os.getpgid(process.pid), signal.SIGTERM)
                except Exception:
                    pass

            try:
                await asyncio.wait_for(process.wait(), timeout=min(timeout, 3.0) if killed_tree else timeout)
            except asyncio.TimeoutError:
                if sys.platform == "win32":
                    if process.pid:
                        await self._kill_process_tree_win32(process.pid)
                    try:
                        process.kill()
                    except Exception:
                        pass
                else:
                    try:
                        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                    except Exception:
                        process.kill()
                try:
                    await asyncio.wait_for(process.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    # Process did not exit even after force-kill; abandon wait
                    # to avoid blocking the bridge/UI indefinitely.
                    pass

        if self._read_task and not self._read_task.done():
            self._read_task.cancel()
            try:
                await asyncio.wait_for(self._read_task, timeout=0.5)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                pass

        self.session.status = TerminalStatus.STOPPED
        self.session.stopped_at = time.monotonic()
        self.session.exit_code = self.session.process.returncode if self.session.process else None
        self.session.process = None
        self._read_task = None

        return True

    async def restart(self, timeout: float = 10.0) -> bool:
        """Restart the persistent process."""
        if self.session.restart_count >= self.session.max_restarts:
            self.session.status = TerminalStatus.ERROR
            return False

        await self.stop(timeout=timeout)
        self.session.restart_count += 1
        return await self.start()

    def is_alive(self) -> bool:
        """Check if the process is still running."""
        if self.session.process is None:
            return False
        return self.session.process.returncode is None

    def get_status_info(self) -> dict[str, Any]:
        """Return a dictionary of session status information."""
        return {
            "session_id": self.session.session_id,
            "name": self.session.name,
            "command": self.session.command,
            "cwd": str(self.session.cwd),
            "shell": self.session.shell_type,
            "status": self.session.status.value,
            "pid": self.session.pid,
            "exit_code": self.session.exit_code,
            "ports": self.session.ports,
            "started_at": self.session.started_at,
            "stopped_at": self.session.stopped_at,
            "restart_count": self.session.restart_count,
            "output_lines": len(self.session.output),
            "is_alive": self.is_alive(),
        }


class TerminalManager:
    """Manages multiple persistent terminal sessions."""

    def __init__(self) -> None:
        self._sessions: dict[str, PersistentTerminal] = {}

    def create(
        self,
        name: str,
        command: str,
        cwd: Path,
        shell_type: str = "bash",
        auto_restart: bool = False,
        startup_timeout: float = 30.0,
        detach: bool = True,
    ) -> PersistentTerminal:
        """Create a new terminal session."""
        if shell_type == "bash":  # Backward-compatible default for old callers.
            from tools.core.shells import select_shell
            shell_type = select_shell(cwd=cwd).info.type.value
        session = TerminalSession(
            name=name,
            command=command,
            cwd=cwd,
            shell_type=shell_type,
            auto_restart=auto_restart,
            startup_timeout=startup_timeout,
            detach=detach,
        )
        terminal = PersistentTerminal(session)
        self._sessions[name] = terminal
        return terminal

    def get(self, name: str) -> PersistentTerminal | None:
        """Get an existing terminal session by name."""
        return self._sessions.get(name)

    def get_by_session_id(self, session_id: str) -> PersistentTerminal | None:
        """Get a terminal session by session ID."""
        for terminal in self._sessions.values():
            if terminal.session_id == session_id:
                return terminal
        return None

    def list_sessions(self) -> list[PersistentTerminal]:
        """List all terminal sessions."""
        return list(self._sessions.values())

    def remove(self, name: str) -> bool:
        """Remove a terminal session (stops it first)."""
        terminal = self._sessions.get(name)
        if terminal:
            if terminal.status == TerminalStatus.RUNNING:
                asyncio.create_task(terminal.stop())
            del self._sessions[name]
            return True
        return False

    async def stop_all(self) -> None:
        """Stop all terminal sessions."""
        for terminal in self._sessions.values():
            if terminal.status == TerminalStatus.RUNNING:
                await terminal.stop()

    def running_sessions(self) -> list[PersistentTerminal]:
        """List currently running sessions."""
        return [
            t for t in self._sessions.values()
            if t.status == TerminalStatus.RUNNING
        ]


# Global terminal manager instance.
_terminal_manager: TerminalManager | None = None


def get_terminal_manager() -> TerminalManager:
    """Get the global terminal manager (singleton)."""
    global _terminal_manager
    if _terminal_manager is None:
        _terminal_manager = TerminalManager()
    return _terminal_manager
