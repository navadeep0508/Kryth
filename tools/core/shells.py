"""
KRYTH Shell Abstraction — cross-platform shell detection and execution.

Provides shell adapters for Windows (CMD, PowerShell, Git Bash, WSL Bash)
and POSIX (Bash, Zsh, Sh) platforms. Each adapter handles command invocation,
argument escaping, environment handling, working directory, exit codes,
output streaming, and process termination for its specific shell.

Never blindly translates commands between shells — each command is executed
in the shell it was written for.
"""

from __future__ import annotations

import abc
import asyncio
import codecs
from functools import lru_cache
import os
import re
import shlex
import signal
import sys
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class ShellFamily(str, Enum):
    """Broad shell family for capability grouping."""

    WINDOWS_CMD = "cmd"
    WINDOWS_POWERSHELL = "powershell"
    POSIX = "posix"


class ShellType(str, Enum):
    """Concrete shell types detected on the system."""

    CMD = "cmd"
    POWERSHELL = "powershell"
    GIT_BASH = "git_bash"
    WSL_BASH = "wsl_bash"
    LINUX_BASH = "linux_bash"
    MACOS_ZSH = "macos_zsh"
    POSIX_SH = "posix_sh"
    UNKNOWN = "unknown"


@dataclass
class ShellInfo:
    """Describes a detected shell."""

    type: ShellType
    family: ShellFamily
    executable: str | None
    version: str | None = None
    available: bool = False


@dataclass
class ExecutionResult:
    """Result of executing a command in a shell."""

    success: bool
    output: str
    error: str | None = None
    exit_code: int | None = None
    timed_out: bool = False
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float = 0.0
    truncated: bool = False


# Combined output kept in a tool result. Beyond this the model receives a
# marker and the metadata is capped too, so a runaway command cannot pin
# hundreds of megabytes in the context or the event log.
MAX_OUTPUT_CHARS = 100 * 1024
_PIPE_DRAIN_GRACE_SECONDS = 0.5


class ShellMismatchError(ValueError):
    """Raised when a command contains syntax exclusive to another shell."""


def validate_command_shell(command: str, shell_type: ShellType | str) -> None:
    """Reject unmistakable PowerShell cmdlets when the configured shell differs."""
    selected = shell_type if isinstance(shell_type, ShellType) else ShellType(shell_type)
    if selected == ShellType.POWERSHELL:
        return
    if re.search(r"(?<![\w-])(?:Get|Set|New|Remove|Invoke|Write|Test|ConvertTo|Where|Select|Import|Export)-[A-Za-z]+", command):
        raise ShellMismatchError(
            f"PowerShell cmdlet syntax was provided, but the configured shell is '{selected.value}'. "
            "Select PowerShell explicitly or rewrite the command for the configured shell."
        )


def _has_unquoted_logical_operator(command: str) -> str | None:
    """Return '&&' or '||' if present outside single/double quotes."""
    in_single = False
    in_double = False
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if ch == "`" and not in_single and i + 1 < n:
            i += 2
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double and i + 1 < n:
            pair = command[i:i + 2]
            if pair in ("&&", "||"):
                return pair
        i += 1
    return None


def _is_powershell_7_or_newer(version: str | None) -> bool:
    if not version:
        return False
    match = re.search(r"(\d+)", str(version))
    return bool(match and int(match.group(1)) >= 7)


def detect_command_shell_conflict(
    command: str,
    shell_type: ShellType | str,
    shell_version: str | None = None,
) -> str | None:
    """Detect shell-specific syntax that may be incompatible with the target shell.

    Uses command-specific compatibility checks rather than broad rejection rules.
    Many CMD commands work in PowerShell via aliases or external executables, so
    only truly problematic patterns are flagged.

    Returns a description of the conflict, or None if no conflict is detected.
    """
    selected = shell_type if isinstance(shell_type, ShellType) else ShellType(shell_type)
    lowered = command.lower().strip()
    words = lowered.split()
    first_word = words[0] if words else ""

    if selected == ShellType.POWERSHELL:
        # Windows PowerShell 5.x does not support Bash/CMD '&&' or '||' separators.
        if not _is_powershell_7_or_newer(shell_version):
            op = _has_unquoted_logical_operator(command)
            if op is not None:
                return (
                    f"SHELL_MISMATCH: The token '{op}' is not a valid statement separator "
                    "in this version of PowerShell. Use ';' (or 'if ($?) { ... }' for "
                    "conditional chaining), or pass 'cwd' instead of 'cd <dir> && ...'."
                )
        # CMD-only commands with no PowerShell equivalent.
        cmd_only = {"ver", "vol"}
        if first_word in cmd_only:
            return (
                f"'{first_word}' is a CMD command; "
                "use PowerShell equivalents ($PSVersionTable for version, "
                "Get-Volume for volume info)."
            )
        # CMD environment variable syntax: set VAR=value
        if re.match(r"^set\s+\w+=", lowered):
            return (
                "CMD 'set VAR=value' syntax; use PowerShell "
                "$env:VAR = 'value' or Set-Variable."
            )
        # CMD variable expansion: %VAR%
        if re.search(r"%[A-Za-z_][A-Za-z0-9_]*%", command):
            return (
                "CMD %VAR% expansion detected; use PowerShell $env:VAR "
                "or the variable's PowerShell equivalent."
            )

    if selected == ShellType.CMD:
        # PowerShell cmdlets in CMD are already caught by validate_command_shell,
        # but also flag PowerShell-specific operators.
        ps_operators = {"-eq", "-ne", "-lt", "-gt", "-like", "-match"}
        for op in ps_operators:
            if op in lowered:
                return (
                    f"PowerShell operator '{op}' detected; "
                    "use CMD equivalents (==, !=, etc.)."
                )
                break

    return None


def parse_directory_change(command: str, shell_type: ShellType | str) -> str | None:
    """Return a target for a standalone cd/Set-Location command, if present."""
    selected = shell_type if isinstance(shell_type, ShellType) else ShellType(shell_type)
    match = re.fullmatch(
        r"\s*(?:cd|chdir|Set-Location|sl)\s+(?:(?:/d|--|-[Pp]ath)\s+)?(.+?)\s*",
        command,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    value = match.group(1).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
        if selected == ShellType.POWERSHELL and value.startswith("'"):
            value = value.replace("''", "'")
    return value


class ShellAdapter(abc.ABC):
    """Base class for shell adapters.

    Subclasses implement shell-specific invocation, escaping, and teardown.
    """

    def __init__(self, info: ShellInfo) -> None:
        self.info = info

    @abc.abstractmethod
    def build_command(self, command: str, cwd: Path | None = None) -> list[str]:
        """Build the process argument list for executing *command*."""

    @abc.abstractmethod
    def escape_argument(self, argument: str) -> str:
        """Escape a single argument for this shell's command line."""

    @abc.abstractmethod
    def env_vars(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        """Return the environment block for this shell."""

    def terminate_process(self, process: asyncio.subprocess.Process) -> None:
        """Best-effort termination of a running process and its process tree."""
        if sys.platform == "win32":
            try:
                import subprocess
                subprocess.run(
                    ["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True, timeout=5, check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass
        else:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass

    async def _terminate_process_async(self, process: asyncio.subprocess.Process) -> None:
        """Terminate *process* and its child tree off the asyncio event loop."""
        await asyncio.to_thread(self.terminate_process, process)

    @staticmethod
    def _close_stream_transport(stream: asyncio.StreamReader | None) -> None:
        transport = getattr(stream, "_transport", None)
        close_fn = getattr(transport, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass

    async def execute(
        self,
        command: str,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        timeout: int = 120,
        progress_callback: Any | None = None,
    ) -> ExecutionResult:
        """Execute *command* in this shell and stream output."""
        args = self.build_command(command, cwd)
        shell_env = self.env_vars(env)

        started = time.monotonic()
        process_options: dict[str, Any] = {
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
            "cwd": cwd,
            "env": shell_env,
        }
        if sys.platform == "win32":
            import subprocess

            process_options["stdin"] = asyncio.subprocess.DEVNULL
            # CREATE_NO_WINDOW keeps the child headless: without it every
            # shell call in an agent loop flashes a console window open and
            # closed again. Do NOT add CREATE_NEW_PROCESS_GROUP: under that
            # flag PowerShell waits for descendants that inherited stdout/stderr
            # to release the pipe before exiting, which stalls shell.execute()
            # on detached grandchild processes. Process-tree teardown still
            # works via taskkill /T.
            process_options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            process_options["start_new_session"] = True
        try:
            process = await asyncio.create_subprocess_exec(*args, **process_options)
        except OSError:
            # Some embedded Windows hosts expose pipe handles that asyncio
            # cannot duplicate. Keep the same executable/args and use the
            # synchronous subprocess API on a worker thread in that case.
            if sys.platform != "win32":
                raise
            return await asyncio.to_thread(
                self._execute_windows_fallback, args, command, cwd, shell_env,
                timeout, progress_callback, started,
            )

        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []

        stdout_task = asyncio.create_task(
            self._pump(process.stdout, stdout_chunks, progress_callback)
        )
        stderr_task = asyncio.create_task(
            self._pump(process.stderr, stderr_chunks, progress_callback)
        )
        pumps = asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

        async def _cancel_pumps() -> None:
            if not pumps.done():
                pumps.cancel()
            # A cancelled pump may not unwind promptly on Windows when a
            # detached grandchild inherited stdout/stderr and keeps the pipe
            # open, so bound the wait instead of blocking until that child exits.
            try:
                await asyncio.wait_for(pumps, timeout=_PIPE_DRAIN_GRACE_SECONDS)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                pass
            self._close_stream_transport(process.stdout)
            self._close_stream_transport(process.stderr)

        # Poll the process exit code instead of awaiting process.wait():
        # asyncio's wait() only resolves once every inherited pipe has closed,
        # so a detached grandchild that inherited stdout/stderr would stall
        # shell.execute() until that grandchild exits. Polling returncode
        # resolves as soon as the main process terminates.
        try:
            deadline = started + timeout
            while process.returncode is None:
                if time.monotonic() >= deadline:
                    raise asyncio.TimeoutError
                await asyncio.sleep(0.05)
        except asyncio.TimeoutError:
            await _cancel_pumps()
            await self._terminate_process_async(process)
            await self._reap(process)
            return ExecutionResult(
                success=False,
                output="".join(stdout_chunks),
                error="".join(stderr_chunks),
                exit_code=process.returncode,
                timed_out=True,
                stdout="".join(stdout_chunks),
                stderr="".join(stderr_chunks),
                duration_seconds=time.monotonic() - started,
            )
        except asyncio.CancelledError:
            # The tool deadline cancelled us. Kill the child tree before
            # unwinding so no process outlives the turn.
            await _cancel_pumps()
            await self._terminate_process_async(process)
            await self._reap(process)
            raise

        # Once the process itself has exited, allow a brief grace period to drain
        # buffered kernel pipe data. If a detached grandchild (such as npm update
        # notifier or a background daemon on Windows) inherited stdout/stderr and
        # keeps them open past exit, stop waiting instead of stalling until timeout.
        if not pumps.done():
            try:
                await asyncio.wait_for(
                    asyncio.shield(pumps), timeout=_PIPE_DRAIN_GRACE_SECONDS
                )
            except asyncio.TimeoutError:
                await _cancel_pumps()

        exit_code = process.returncode
        stdout = "".join(stdout_chunks)
        stderr = "".join(stderr_chunks)

        output = ""
        if stdout.strip():
            output += stdout.rstrip()
        if stderr.strip():
            output += "\n--- stderr ---\n" + stderr.rstrip()
        if exit_code != 0:
            output += f"\nExit code: {exit_code}"

        truncated = len(output) > MAX_OUTPUT_CHARS
        if truncated:
            output = output[:MAX_OUTPUT_CHARS] + "\n.. [output truncated]"

        return ExecutionResult(
            success=exit_code == 0,
            output=output,
            error=stderr if exit_code != 0 else None,
            exit_code=exit_code,
            timed_out=False,
            stdout=stdout[:MAX_OUTPUT_CHARS],
            stderr=stderr[:MAX_OUTPUT_CHARS],
            duration_seconds=time.monotonic() - started,
            truncated=truncated,
        )

    @staticmethod
    async def _reap(process: asyncio.subprocess.Process) -> None:
        """Wait briefly for a killed child without propagating cancellation."""

        try:
            await asyncio.shield(
                asyncio.wait_for(process.wait(), timeout=5.0)
            )
        except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
            pass

    def _execute_windows_fallback(
        self, args: list[str], command: str, cwd: Path | None,
        shell_env: dict[str, str], timeout: int, progress_callback: Any | None,
        started: float,
    ) -> ExecutionResult:
        import subprocess
        import threading

        process = subprocess.Popen(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd,
            env=shell_env, text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []

        def _drain(pipe: Any, sink: list[str]) -> None:
            if pipe is None:
                return
            try:
                while True:
                    chunk = pipe.read(4096)
                    if not chunk:
                        break
                    sink.append(chunk)
                    if progress_callback and sink is stdout_chunks:
                        try:
                            progress_callback(chunk)
                        except Exception:
                            pass
            except (OSError, ValueError):
                pass

        t_out = threading.Thread(target=_drain, args=(process.stdout, stdout_chunks), daemon=True)
        t_err = threading.Thread(target=_drain, args=(process.stderr, stderr_chunks), daemon=True)
        t_out.start()
        t_err.start()

        try:
            process.wait(timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            try:
                subprocess.run(
                    ["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True, timeout=5, check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except (OSError, subprocess.SubprocessError):
                process.kill()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
            timed_out = True

        t_out.join(timeout=_PIPE_DRAIN_GRACE_SECONDS)
        t_err.join(timeout=_PIPE_DRAIN_GRACE_SECONDS)
        for pipe in (process.stdout, process.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except Exception:
                    pass

        stdout = "".join(stdout_chunks)
        stderr = "".join(stderr_chunks)
        exit_code = process.returncode
        output = stdout + (("\n--- stderr ---\n" + stderr) if stderr.strip() else "")
        truncated = len(output) > MAX_OUTPUT_CHARS
        if truncated:
            output = output[:MAX_OUTPUT_CHARS] + "\n.. [output truncated]"
        return ExecutionResult(
            success=not timed_out and exit_code == 0,
            output=output,
            error=stderr or None,
            exit_code=exit_code,
            timed_out=timed_out,
            stdout=stdout[:MAX_OUTPUT_CHARS],
            stderr=stderr[:MAX_OUTPUT_CHARS],
            duration_seconds=time.monotonic() - started,
            truncated=truncated,
        )

    async def _pump(
        self,
        stream: asyncio.StreamReader | None,
        chunks: list[str],
        callback: Any | None,
    ) -> None:
        if stream is None:
            return
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        while True:
            data = await stream.read(8192)
            if not data:
                break
            text = decoder.decode(data)
            if not text:
                continue
            chunks.append(text)
            if callback:
                try:
                    callback(text)
                except Exception:
                    pass
        tail = decoder.decode(b"", final=True)
        if tail:
            chunks.append(tail)
            if callback:
                try:
                    callback(tail)
                except Exception:
                    pass


# ---------------------------------------------------------------------------
# Windows CMD adapter
# ---------------------------------------------------------------------------


class CmdAdapter(ShellAdapter):
    """Windows Command Prompt adapter."""

    def build_command(self, command: str, cwd: Path | None = None) -> list[str]:
        return [self.info.executable or "cmd.exe", "/d", "/s", "/c", command]

    def escape_argument(self, argument: str) -> str:
        # CMD escaping: wrap in double quotes, escape internal quotes and carets.
        escaped = argument.replace("^", "^^").replace('"', '\\"')
        return f'"{escaped}"'

    def env_vars(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        if extra:
            env.update(extra)
        return env


# ---------------------------------------------------------------------------
# Windows PowerShell adapter
# ---------------------------------------------------------------------------


class PowerShellAdapter(ShellAdapter):
    """Windows PowerShell adapter."""

    @staticmethod
    def _with_exit_code(command: str) -> str:
        """Wrap a command so the process exit code reflects what it did.

        `powershell.exe -Command <cmd>` loses a native command's exit code
        (every failure surfaces as 1). This wrapper propagates
        `$LASTEXITCODE`, turns an uncaught error into exit 1, and exits 0 only
        when the payload actually succeeded.
        """

        return (
            # Emit UTF-8 regardless of the console code page, otherwise a
            # piped child mangles non-ASCII output into replacement chars.
            "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false; "
            "$OutputEncoding = [Console]::OutputEncoding; "
            "$__kryth_ok = $true; "
            "try { " + command + " } "
            "catch { Write-Error $_; $__kryth_ok = $false }; "
            "if ($null -ne $LASTEXITCODE -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; "
            "if (-not $__kryth_ok) { exit 1 }; "
            "if (-not $?) { exit 1 }; "
            "exit 0"
        )

    def build_command(self, command: str, cwd: Path | None = None) -> list[str]:
        # -NoProfile skips the user profile (slow, and can print banners that
        # corrupt captured output); -NonInteractive stops PowerShell from
        # blocking on a prompt when a command needs input it will never get.
        return [
            self.info.executable or "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            self._with_exit_code(command),
        ]

    def escape_argument(self, argument: str) -> str:
        # PowerShell single-quote strings: escape internal single quotes by doubling.
        escaped = argument.replace("'", "''")
        return f"'{escaped}'"

    def env_vars(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        if extra:
            env.update(extra)
        return env


# ---------------------------------------------------------------------------
# Git Bash adapter (Windows)
# ---------------------------------------------------------------------------


class GitBashAdapter(ShellAdapter):
    """Git Bash on Windows (bash.exe from Git for Windows)."""

    # Common Git Bash installation locations.
    _CANDIDATES = [
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files (x86)\Git\bin\bash.exe",
        os.path.expandvars(r"%PROGRAMFILES%\Git\bin\bash.exe"),
        os.path.expandvars(r"%PROGRAMFILES(X86)%\Git\bin\bash.exe"),
    ]

    def __init__(self, info: ShellInfo) -> None:
        super().__init__(info)
        self._bash_exe = self._find_bash()

    def _find_bash(self) -> str | None:
        for candidate in self._CANDIDATES:
            if candidate and os.path.isfile(candidate):
                return candidate
        # Fall back to PATH lookup.
        import shutil

        found = shutil.which("bash.exe")
        if found:
            return found
        return None

    def build_command(self, command: str, cwd: Path | None = None) -> list[str]:
        bash = self._bash_exe or "bash.exe"
        return [bash, "-c", command]

    def escape_argument(self, argument: str) -> str:
        return shlex.quote(argument)

    def env_vars(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        if extra:
            env.update(extra)
        return env


# ---------------------------------------------------------------------------
# WSL Bash adapter (Windows)
# ---------------------------------------------------------------------------


class WslBashAdapter(ShellAdapter):
    """WSL Bash accessed via wsl.exe from Windows."""

    def build_command(self, command: str, cwd: Path | None = None) -> list[str]:
        return [self.info.executable or "wsl", "bash", "-c", command]

    def escape_argument(self, argument: str) -> str:
        return shlex.quote(argument)

    def env_vars(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        if extra:
            env.update(extra)
        return env


# ---------------------------------------------------------------------------
# POSIX shell adapters (Linux/macOS)
# ---------------------------------------------------------------------------


class LinuxBashAdapter(ShellAdapter):
    """Linux Bash adapter."""

    def __init__(self, info: ShellInfo) -> None:
        super().__init__(info)
        self._bash = info.executable or "/bin/bash"

    def build_command(self, command: str, cwd: Path | None = None) -> list[str]:
        return [self._bash, "-c", command]

    def escape_argument(self, argument: str) -> str:
        return shlex.quote(argument)

    def env_vars(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        if extra:
            env.update(extra)
        return env


class MacosZshAdapter(ShellAdapter):
    """macOS Zsh adapter."""

    def __init__(self, info: ShellInfo) -> None:
        super().__init__(info)
        self._zsh = info.executable or "/bin/zsh"

    def build_command(self, command: str, cwd: Path | None = None) -> list[str]:
        return [self._zsh, "-c", command]

    def escape_argument(self, argument: str) -> str:
        return shlex.quote(argument)

    def env_vars(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        if extra:
            env.update(extra)
        return env


class PosixShAdapter(ShellAdapter):
    """Generic POSIX sh adapter."""

    def __init__(self, info: ShellInfo) -> None:
        super().__init__(info)
        self._sh = info.executable or "/bin/sh"

    def build_command(self, command: str, cwd: Path | None = None) -> list[str]:
        return [self._sh, "-c", command]

    def escape_argument(self, argument: str) -> str:
        return shlex.quote(argument)

    def env_vars(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        if extra:
            env.update(extra)
        return env


# ---------------------------------------------------------------------------
# Shell detection
# ---------------------------------------------------------------------------


def detect_os() -> str:
    """Return the operating system name: 'windows', 'linux', 'darwin'."""
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "darwin"
    if sys.platform.startswith("linux"):
        return "linux"
    return "unknown"


def _shell_executable_available(executable: str | None) -> bool:
    if not executable:
        return False
    import shutil

    return bool(shutil.which(executable))


@lru_cache(maxsize=16)
def _shell_version(shell_type: ShellType, executable: str | None) -> str | None:
    """Return a short version string without invoking a command shell."""
    if not executable:
        return None
    import subprocess

    probes = {
        ShellType.CMD: [executable, "/d", "/c", "ver"],
        ShellType.POWERSHELL: [executable, "-NoProfile", "-NonInteractive", "-Command", "$PSVersionTable.PSVersion.ToString()"],
        ShellType.GIT_BASH: [executable, "--version"],
        ShellType.LINUX_BASH: [executable, "--version"],
        ShellType.MACOS_ZSH: [executable, "--version"],
        ShellType.POSIX_SH: [executable, "--version"],
        ShellType.WSL_BASH: [executable, "bash", "--version"],
    }
    try:
        result = subprocess.run(
            probes[shell_type], capture_output=True, text=True, timeout=2,
            check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        output = (result.stdout or result.stderr).replace("\x00", "").strip()
        if shell_type == ShellType.WSL_BASH:
            # `wsl.exe` can exist even when no Linux distribution has been
            # installed yet. In that state it prints setup guidance instead
            # of Bash's version, so do not report WSL Bash as available.
            match = re.search(r"GNU bash, version[^\r\n]*", output)
            return match.group(0)[:160] if match else None
        text = output.splitlines()
        return text[0][:160] if text else None
    except (OSError, subprocess.SubprocessError):
        return None


def _shell_info(shell_type: ShellType, family: ShellFamily, executable: str,
                available: bool = True) -> ShellInfo:
    return ShellInfo(
        type=shell_type, family=family, executable=executable,
        version=_shell_version(shell_type, executable) if available else None,
        available=available,
    )


@lru_cache(maxsize=1)
def detect_available_shells() -> list[ShellInfo]:
    """Detect all shells available on the current system.

    Results are cached to avoid repeated expensive version probes
    (e.g. ``cmd /c ver``, ``powershell -Command $PSVersionTable``,
    ``bash --version``) on every ``select_shell()`` call.

    Returns a list of ShellInfo, ordered by preference for the current OS.
    Callers should not mutate the returned list.
    """
    return _detect_available_shells_uncached()


def _detect_available_shells_uncached() -> list[ShellInfo]:
    os_name = detect_os()
    shells: list[ShellInfo] = []

    if os_name == "windows":
        # CMD is always available on Windows.
        shells.append(
            ShellInfo(
                type=ShellType.CMD,
                family=ShellFamily.WINDOWS_CMD,
                executable="cmd.exe",
                available=True,
            )
        )

        # PowerShell.
        if _shell_executable_available("powershell.exe"):
            shells.append(
                ShellInfo(
                    type=ShellType.POWERSHELL,
                    family=ShellFamily.WINDOWS_POWERSHELL,
                    executable="powershell.exe",
                    available=True,
                )
            )

        # Git Bash.
        bash_path = None
        for candidate in (
            r"C:\Program Files\Git\bin\bash.exe",
            r"C:\Program Files (x86)\Git\bin\bash.exe",
            os.path.expandvars(r"%PROGRAMFILES%\Git\bin\bash.exe"),
            os.path.expandvars(r"%PROGRAMFILES(X86)%\Git\bin\bash.exe"),
        ):
            if candidate and os.path.isfile(candidate):
                bash_path = candidate
                break
        if not bash_path:
            import shutil

            found = shutil.which("bash.exe")
            if found:
                bash_path = found
        if bash_path:
            shells.append(
                ShellInfo(
                    type=ShellType.GIT_BASH,
                    family=ShellFamily.POSIX,
                    executable=bash_path,
                    available=True,
                )
            )

        # WSL.
        import shutil

        wsl_executable = shutil.which("wsl")
        wsl_version = _shell_version(ShellType.WSL_BASH, wsl_executable)
        if wsl_version:
            shells.append(
                ShellInfo(
                    type=ShellType.WSL_BASH,
                    family=ShellFamily.POSIX,
                    executable=wsl_executable,
                    version=wsl_version,
                    available=True,
                )
            )

    elif os_name == "darwin":
        shells.append(
            ShellInfo(
                type=ShellType.MACOS_ZSH,
                family=ShellFamily.POSIX,
                executable="/bin/zsh",
                available=_shell_executable_available("/bin/zsh"),
            )
        )
        shells.append(
            ShellInfo(
                type=ShellType.POSIX_SH,
                family=ShellFamily.POSIX,
                executable="/bin/sh",
                available=_shell_executable_available("/bin/sh"),
            )
        )
        if _shell_executable_available("/bin/bash"):
            shells.append(
                ShellInfo(
                    type=ShellType.LINUX_BASH,
                    family=ShellFamily.POSIX,
                    executable="/bin/bash",
                    available=True,
                )
            )

    else:  # linux and unknown
        shells.append(
            ShellInfo(
                type=ShellType.LINUX_BASH,
                family=ShellFamily.POSIX,
                executable="/bin/bash",
                available=_shell_executable_available("/bin/bash"),
            )
        )
        shells.append(
            ShellInfo(
                type=ShellType.POSIX_SH,
                family=ShellFamily.POSIX,
                executable="/bin/sh",
                available=_shell_executable_available("/bin/sh"),
            )
        )
        if _shell_executable_available("/bin/zsh"):
            shells.append(
                ShellInfo(
                    type=ShellType.MACOS_ZSH,
                    family=ShellFamily.POSIX,
                    executable="/bin/zsh",
                    available=True,
                )
            )

    for info in shells:
        if info.available and info.version is None:
            info.version = _shell_version(info.type, info.executable)
    return shells


def detect_configured_shell() -> ShellType | None:
    """Detect the user's configured interactive shell from environment."""
    if sys.platform == "win32":
        explicit = os.environ.get("KRYTH_SHELL", "").strip().lower()
        aliases = {"powershell": ShellType.POWERSHELL, "pwsh": ShellType.POWERSHELL,
                   "cmd": ShellType.CMD, "git-bash": ShellType.GIT_BASH,
                   "git_bash": ShellType.GIT_BASH, "wsl": ShellType.WSL_BASH,
                   "wsl-bash": ShellType.WSL_BASH, "wsl_bash": ShellType.WSL_BASH}
        if explicit:
            return aliases.get(explicit)
        # Check for WSL indicator.
        if os.environ.get("WSL_DISTRO_NAME"):
            return ShellType.WSL_BASH
        # PSModulePath is the strongest indicator that PowerShell is the
        # configured interactive shell. Check it before MSYSTEM/GIT_BASH so
        # that PowerShell wins when both a Git Bash environment (MSYSTEM) and
        # PowerShell (PSModulePath) are present.
        if os.environ.get("PSModulePath"):
            return ShellType.POWERSHELL
        if os.environ.get("MSYSTEM") or os.environ.get("GIT_BASH"):
            return ShellType.GIT_BASH
        # Default Windows shell is CMD only when no host-shell marker exists.
        return ShellType.CMD
    shell_env = os.environ.get("SHELL", "")
    if "zsh" in shell_env:
        return ShellType.MACOS_ZSH
    if "bash" in shell_env:
        return ShellType.LINUX_BASH
    if "sh" in shell_env:
        return ShellType.POSIX_SH
    return None


def detect_shell_from_cwd(cwd: Path | str | None) -> ShellType | None:
    """Detect shell type from the working directory path (WSL indicator)."""
    if not cwd:
        return None
    cwd_str = str(cwd)
    if cwd_str.startswith("//wsl$") or "wsl" in cwd_str.lower():
        return ShellType.WSL_BASH
    return None


def select_shell(
    preferred: ShellType | str | None = None,
    cwd: Path | str | None = None,
) -> ShellAdapter:
    """Select the best available shell adapter.

    Priority:
    1. Explicitly requested shell type (if available).
    2. Configured shell from environment (if available).
    3. CWD-based hint (WSL).
    4. OS default (CMD on Windows, Bash/Zsh on POSIX).
    """
    available = {s.type: s for s in detect_available_shells()}

    # 1. Explicit preference.
    if preferred:
        pref = ShellType(preferred) if not isinstance(preferred, ShellType) else preferred
        if pref not in available or not available[pref].available:
            raise RuntimeError(f"Configured shell '{pref.value}' is not available")
        return _adapter_for(available[pref])

    # 2. Configured shell.
    configured = detect_configured_shell()
    if configured and configured in available and available[configured].available:
        return _adapter_for(available[configured])

    # 3. CWD hint.
    cwd_hint = detect_shell_from_cwd(cwd)
    if cwd_hint and cwd_hint in available and available[cwd_hint].available:
        return _adapter_for(available[cwd_hint])

    # 4. OS default.
    os_name = detect_os()
    if os_name == "windows":
        if ShellType.CMD in available:
            return _adapter_for(available[ShellType.CMD])
        # Fall back to first available.
        for info in detect_available_shells():
            if info.available:
                return _adapter_for(info)
    elif os_name == "darwin":
        for st in (ShellType.MACOS_ZSH, ShellType.LINUX_BASH, ShellType.POSIX_SH):
            if st in available and available[st].available:
                return _adapter_for(available[st])
    else:
        for st in (ShellType.LINUX_BASH, ShellType.POSIX_SH):
            if st in available and available[st].available:
                return _adapter_for(available[st])

    # Last resort: raise if nothing available.
    raise RuntimeError("No shell adapter available on this system")


def _adapter_for(info: ShellInfo) -> ShellAdapter:
    """Create the appropriate adapter for a ShellInfo."""
    adapters: dict[ShellType, type[ShellAdapter]] = {
        ShellType.CMD: CmdAdapter,
        ShellType.POWERSHELL: PowerShellAdapter,
        ShellType.GIT_BASH: GitBashAdapter,
        ShellType.WSL_BASH: WslBashAdapter,
        ShellType.LINUX_BASH: LinuxBashAdapter,
        ShellType.MACOS_ZSH: MacosZshAdapter,
        ShellType.POSIX_SH: PosixShAdapter,
    }
    adapter_cls = adapters.get(info.type)
    if adapter_cls is None:
        raise ValueError(f"No adapter for shell type: {info.type}")
    return adapter_cls(info)


# ---------------------------------------------------------------------------
# Command → shell inference (informational, never mutates the command)
# ---------------------------------------------------------------------------


def infer_shell_type(command: str) -> ShellType:
    """Infer the likely shell type from a command string.

    This is informational only — the command is always executed in the
    shell selected by select_shell(), never translated between shells.
    """
    lowered = command.lower().strip()
    words = lowered.split()
    first_word = words[0] if words else ""

    # PowerShell cmdlets: Verb-Noun pattern.
    if re.match(r"^[a-z]+-[a-z]+$", first_word):
        return ShellType.POWERSHELL

    ps_cmds = {
        "invoke-webrequest", "invoke-restmethod", "get-process",
        "stop-process", "get-service", "set-executionpolicy",
        "import-module", "export-csv", "convertto-json",
        "get-childitem", "get-content", "set-content",
        "new-item", "remove-item", "copy-item", "move-item",
        "get-command", "get-help", "get-member",
        "where-object", "foreach-object", "select-object",
        "write-host", "write-output", "write-error",
        "test-connection", "test-path",
        "start-process", "stop-process",
        "get-eventlog", "get-wmiobject",
    }
    if first_word in ps_cmds:
        return ShellType.POWERSHELL

    # PowerShell aliases.
    ps_aliases = {"gci", "gc", "sc", "ni", "ri", "cp", "mv", "gcm", "gh", "select", "where", "foreach"}
    if first_word in ps_aliases:
        return ShellType.POWERSHELL

    # CMD-specific commands.
    cmd_cmds = {
        "dir", "cls", "copy", "del", "erase", "ren", "type", "vol",
        "tasklist", "taskkill", "ipconfig", "netstat", "sfc",
        "chkdsk", "diskpart", "reg", "net", "sc", "shutdown",
        "ver", "md", "rd", "cd",
    }
    if first_word in cmd_cmds:
        return ShellType.CMD

    return ShellType.LINUX_BASH


__all__ = [
    "ShellFamily",
    "ShellType",
    "ShellInfo",
    "ExecutionResult",
    "ShellAdapter",
    "CmdAdapter",
    "PowerShellAdapter",
    "GitBashAdapter",
    "WslBashAdapter",
    "LinuxBashAdapter",
    "MacosZshAdapter",
    "PosixShAdapter",
    "detect_os",
    "detect_available_shells",
    "detect_configured_shell",
    "detect_shell_from_cwd",
    "select_shell",
    "infer_shell_type",
    "detect_command_shell_conflict",
]
