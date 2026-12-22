import asyncio
import os
import fnmatch
from pathlib import Path
import re
import sys

from pydantic import BaseModel, Field

from tools.base import Tool, ToolConfirmation, ToolInvocation, ToolKind, ToolResult
from tools.core.shells import (
    select_shell, validate_command_shell, detect_command_shell_conflict, ShellMismatchError,
    parse_directory_change,
)
from tools.core.long_running import LongRunningInfo, detect_long_running
from tools.core.persistent_terminal import get_terminal_manager, TerminalStatus
from tools.core.tool_supervisor import should_prefer_native, recommend_native_tool
from utils.development_supervisor import DevelopmentSupervisor
from utils.paths import (
    is_managed_global_path,
    is_within,
    resolve_unrestricted_path,
)

# Whole programs. Their names also occur inside ordinary text, as in
# `git commit -m "fix reboot"`, so they only count where a command can start.
DANGEROUS_PROGRAMS = frozenset({
    "shutdown",
    "reboot",
    "halt",
    "poweroff",
    "mkfs",
    "fdisk",
    "parted",
})

# Specific enough that seeing them anywhere is reason enough to stop, quoted
# or not: `bash -c "rm -rf /"` is not a mention, it is the thing itself.
DANGEROUS_FRAGMENTS = frozenset({
    "rm -rf /",
    "rm -rf ~",
    "rm -rf /*",
    "dd if=/dev/zero",
    "dd if=/dev/random",
    ":(){ :|:& };:",
    "chmod 777 /",
    "chmod -R 777",
    "init 0",
    "init 6",
})

DANGEROUS_COMMANDS = DANGEROUS_PROGRAMS | DANGEROUS_FRAGMENTS

# Start of the string, or right after an operator that ends the previous
# command, with an optional sudo in front so `sudo reboot` still counts.
_COMMAND_POSITION = r'(?:^|[;&|]|\n)\s*(?:sudo\s+)?'

def find_blocked_entry(command: str) -> str | None:
    """Return the dangerous entry this command matches, or None."""

    lowered = command.lower().strip()

    # Compared lowercased on both sides: `chmod -R 777` carries an uppercase R,
    # so matching it against an already-lowercased command never fired.
    for fragment in sorted(DANGEROUS_FRAGMENTS):
        if fragment.lower() in lowered:
            return fragment

    for program in sorted(DANGEROUS_PROGRAMS):
        if re.search(
            _COMMAND_POSITION + re.escape(program) + r'(?![\w-])',
            lowered
        ):
            return program

    return None

class BashParams(BaseModel):

    command: str = Field(
        ...,
        description='The bash command used to execute system commands',
    )

    timeout: int = Field(
        120,
        ge=1,
        le=600,
        description='Timeout in seconds (defaulted: 120s, up to 600s for slow installs/builds)'
    )

    cwd: str | None = Field(
        None,
        description='The working directory for the command to be ran'
    )


_PACKAGE_INSTALL_RE = re.compile(
    r"(?:^|[;&|]\s*)(?:"
    r"(?:npm|pnpm|yarn|bun)\s+(?:install|i|add|ci|create|dlx|run\s+build)\b|"
    r"npx\b|"
    r"(?:pip|pip3|uv)\s+(?:pip\s+)?(?:install|sync)\b|"
    r"cargo\s+build\b"
    r")",
    re.IGNORECASE,
)

_NONINTERACTIVE_ENV_DEFAULTS: dict[str, str] = {
    "CI": "true",
    "NONINTERACTIVE": "1",
    "NEXT_TELEMETRY_DISABLED": "1",
    "npm_config_yes": "true",
    "npm_config_fund": "false",
    "npm_config_audit": "false",
    "npm_config_update_notifier": "false",
    "npm_config_progress": "false",
    "npm_config_fetch_timeout": "20000",
    "npm_config_fetch_retries": "2",
    "npm_config_fetch_retry_mintimeout": "1000",
    "npm_config_fetch_retry_maxtimeout": "5000",
}


def resolve_bash_timeout(
    command: str | None,
    requested_timeout: object,
    configured_default: float,
) -> float:
    """Resolve the effective execution timeout for a bash invocation."""
    base = float(configured_default)
    if base < 1.0:
        return base
    if isinstance(requested_timeout, (int, float)) and not isinstance(requested_timeout, bool):
        return max(1.0, min(float(requested_timeout), 600.0))
    if isinstance(command, str) and _PACKAGE_INSTALL_RE.search(command):
        return max(base, 240.0)
    return base

class BashTool(Tool):

    name = 'bash'
    kind = ToolKind.BASH
    description = (
        "Execute a command in the workspace shell (PowerShell on Windows: chain commands "
        "with ';' instead of '&&', or pass the 'cwd' parameter instead of 'cd <dir> && ...')."
    )

    schema = BashParams

    def __init__(self, config):
        super().__init__(config)
        self._session_cwd: Path | None = None
        # True when the current session cwd was explicitly approved because it
        # lives outside the workspace.
        self._session_cwd_approved: bool = False
        self.development_supervisor = DevelopmentSupervisor(config.cwd)

    def _requested_directory(self, invocation: ToolInvocation) -> Path | None:
        """The directory this call would run in, resolved but not validated."""

        params = invocation.params or {}
        raw = params.get("cwd")
        base = invocation.cwd
        if isinstance(raw, str) and raw.strip():
            return resolve_unrestricted_path(base, raw)
        return None

    def _assessment_cwd(self, invocation: ToolInvocation) -> Path:
        """Directory redirections and risk paths are resolved against."""

        requested = self._requested_directory(invocation)
        if requested is not None:
            return requested
        if self._session_cwd is not None:
            return self._session_cwd
        return Path(invocation.cwd)

    def target_paths(self, invocation: ToolInvocation) -> list[Path]:
        """Directories and files this call would touch.

        Returns the execution directory plus every redirection target so the
        registry can route an out-of-workspace shell write through the normal
        approval flow instead of silently writing outside the workspace.
        """

        paths: list[Path] = []
        requested = self._requested_directory(invocation)
        if requested is not None:
            paths.append(requested)
        else:
            command = (invocation.params or {}).get("command")
            if isinstance(command, str) and command.strip():
                try:
                    from tools.core.shells import parse_directory_change, select_shell

                    shell = select_shell(
                        preferred=self.config.terminal_shell,
                        cwd=invocation.cwd,
                    )
                    change = parse_directory_change(command, shell.info.type)
                    if change:
                        paths.append(
                            resolve_unrestricted_path(invocation.cwd, change)
                        )
                except (OSError, ValueError, RuntimeError):
                    pass

        # Include redirection targets: `echo x > out.txt` touches out.txt.
        try:
            from tools.core.command_risk import assess_command

            command = (invocation.params or {}).get("command", "")
            if isinstance(command, str) and command.strip():
                assessment = assess_command(command, self._assessment_cwd(invocation))
                for target in assessment.redirections:
                    if target not in paths:
                        paths.append(target)
        except (OSError, ValueError, RuntimeError):
            pass

        return paths

    def _is_permitted_directory(self, path: Path, invocation: ToolInvocation) -> bool:
        if is_within(path, invocation.cwd):
            return True
        if is_managed_global_path(path):
            return True
        if path in invocation.approved_outside_paths:
            return True
        # A `cd` to an approved directory persists for the session.
        return bool(self._session_cwd_approved and self._session_cwd == path)

    async def get_confirmation(self, invocation: ToolInvocation) -> ToolConfirmation:
        from tools.core.command_risk import assess_command, detect_shell
        from safety.approval import is_credential_path

        params = BashParams(**invocation.params)

        assessment = assess_command(params.command, self._assessment_cwd(invocation))
        shell_type = detect_shell(params.command, self._assessment_cwd(invocation))
        dangerous = assessment.is_destructive or bool(find_blocked_entry(params.command))
        detail = "; ".join(assessment.reasons)

        # Feed every path the command touches into the approval context: file
        # targets, and redirection targets. This lets the ApprovalManager apply
        # credential protection and workspace-boundary checks to shell commands
        # that would otherwise touch paths the approval layer never sees.
        affected_paths: list[Path] = []
        for path in [*assessment.targets, *assessment.redirections]:
            if path not in affected_paths:
                affected_paths.append(path)
        # A read is not a mutation, but a credential read must never be silent:
        # `cat ~/.ssh/id_rsa` is LOW risk and still requires explicit approval.
        for path in assessment.referenced:
            if path not in affected_paths and is_credential_path(path):
                affected_paths.append(path)
        credential_paths = [p for p in affected_paths if is_credential_path(p)]
        if credential_paths:
            dangerous = True

        return ToolConfirmation(
            tool_name=self.name,
            params=invocation.params,
            description=(
                f"Execute ({assessment.risk.value.upper()}): {params.command}"
                + (f" [{detail}]" if detail else "")
            ),
            command=params.command,
            is_dangerous=dangerous,
            risk_level=assessment.risk.value,
            shell_type=shell_type,
            affected_paths=affected_paths,
        )

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        params = BashParams(**invocation.params)

        # Defence in depth: CRITICAL commands are refused here even if the
        # approval layer is bypassed or misconfigured.
        from tools.core.command_risk import assess_command, protection_reason

        assessment_cwd = self._assessment_cwd(invocation)
        assessment = assess_command(params.command, assessment_cwd)
        if assessment.denied:
            return ToolResult.error_result(
                protection_reason(params.command, invocation.cwd)
                or f'Command blocked: {params.command}',
                metadata={
                    'blocked': True,
                    'denied': True,
                    'risk_level': assessment.risk.value,
                    'reasons': list(assessment.reasons),
                    'error_category': 'PERMISSION_DENIED',
                    'error_retryable': False,
                },
            )

        if find_blocked_entry(params.command):
            return ToolResult.error_result(
                f'Command blocked: {params.command}',
                metadata = {
                    'blocked': True
                }
            )
        
        # Resolve, canonicalize (symlinks, junctions, drive letters) and then
        # enforce the same workspace boundary the file tools use.
        requested = self._requested_directory(invocation)
        if requested is not None:
            cwd = requested
        else:
            cwd = self._session_cwd or invocation.cwd
        try:
            cwd = cwd.resolve()
        except (OSError, RuntimeError):
            pass

        if not self._is_permitted_directory(cwd, invocation):
            return ToolResult.error_result(
                f"Working directory is outside the workspace: {cwd}. "
                "Pass the directory as the working directory so it can be "
                "approved explicitly.",
                metadata={
                    "error_category": "INVALID_PATH",
                    "error_retryable": False,
                    "outside_workspace": True,
                },
            )

        # A redirection target outside the workspace is a filesystem write the
        # approval layer must see. Block it unless the backend approved it for
        # this call (credential targets always require explicit approval).
        for target in assessment.redirections:
            try:
                inside = target.resolve().is_relative_to(Path(assessment_cwd).resolve())
            except (OSError, ValueError):
                inside = False
            if not inside and target not in invocation.approved_outside_paths:
                return ToolResult.error_result(
                    f"Redirection target is outside the workspace: {target}. "
                    "Redirect into the workspace or approve the path explicitly.",
                    metadata={
                        "error_category": "INVALID_PATH",
                        "error_retryable": False,
                        "outside_workspace": True,
                        "path": str(target),
                    },
                )

        if not cwd.exists() or not cwd.is_dir():
            return ToolResult.error_result(
                f"Working directory doesn't exist: {cwd}"
            )
        
        env = self._build_environment()

        # Pin and validate the shell before either short or long-running launch.
        try:
            shell = select_shell(preferred=self.config.terminal_shell, cwd=cwd)
            validate_command_shell(params.command, shell.info.type)
            conflict = detect_command_shell_conflict(
                params.command, shell.info.type, shell.info.version
            )
            if conflict and "SHELL_MISMATCH" in conflict:
                raise ShellMismatchError(conflict)
        except (RuntimeError, ValueError) as exc:
            return ToolResult.error_result(
                str(exc),
                metadata={
                    "error_category": "SHELL_MISMATCH" if isinstance(exc, ShellMismatchError) else "CONFIGURATION_ERROR",
                    "error_retryable": False,
                },
            )

        directory_target = parse_directory_change(params.command, shell.info.type)
        if directory_target is not None:
            target = Path(directory_target)
            if not target.is_absolute():
                target = cwd / target
            target = target.resolve()
            if not self._is_permitted_directory(target, invocation):
                return ToolResult.error_result(
                    f"Working directory is outside the workspace: {target}. "
                    "Run the command with cwd set to that directory so it can "
                    "be approved explicitly.",
                    metadata={
                        "error_category": "INVALID_PATH",
                        "error_retryable": False,
                        "outside_workspace": True,
                        "shell": shell.info.type.value,
                    },
                )
            if not target.is_dir():
                return ToolResult.error_result(
                    f"Working directory doesn't exist: {target}",
                    metadata={"error_category": "WORKDIR_NOT_FOUND", "shell": shell.info.type.value},
                )
            self._session_cwd = target
            self._session_cwd_approved = target in invocation.approved_outside_paths or not is_within(target, invocation.cwd)
            return ToolResult.success_result(
                output=f"Working directory: {target}",
                metadata={"shell": shell.info.type.value, "cwd": str(target)},
            )

        self._session_cwd = cwd

        # Detect long-running commands (dev servers, etc.) and run them
        # as persistent background sessions instead of blocking.
        long_running = detect_long_running(params.command, cwd)
        if long_running.is_long_running:
            return await self._execute_long_running(
                invocation, params, cwd, env, long_running
            )

        # Select the appropriate shell adapter. Never label CMD execution as Bash.
        # Shell choice is session/environment configuration. Inferring it from
        # command text silently changes syntax and quoting rules between calls.
        raw_params = invocation.params if isinstance(invocation.params, dict) else {}
        explicit_timeout = raw_params.get("timeout") if "timeout" in raw_params else None
        effective_timeout = int(
            round(
                resolve_bash_timeout(
                    params.command,
                    explicit_timeout,
                    float(getattr(self.config, "tool_timeout_bash", 120.0)),
                )
            )
        )
        effective_timeout = max(1, min(effective_timeout, 600))
        result = await shell.execute(
            command=params.command,
            cwd=cwd,
            env=env,
            timeout=effective_timeout,
            progress_callback=invocation.report_progress,
        )
        self.development_supervisor.record_command(
            params.command,
            cwd,
            result.exit_code,
            result.error or ("Command timed out" if result.timed_out else (
                f"Command exited with code {result.exit_code}" if not result.success else None
            )),
        )

        # Attach a native-tool recommendation when the command could be replaced
        # by a safer native tool. This does not block execution.
        native_rec = recommend_native_tool(params.command)
        native_metadata = {}
        if native_rec is not None:
            native_metadata = {
                "native_tool_recommended": native_rec.tool_name,
                "native_tool_reason": native_rec.reason,
                "native_tool_confidence": native_rec.confidence,
                "native_tool_params": native_rec.params_hint,
            }

        if result.timed_out:
            combined_partial = "\n".join(
                part.strip() for part in (result.stdout, result.stderr) if part and part.strip()
            )
            tail = combined_partial[-1500:].strip()
            msg = f"Command timed out after {effective_timeout}s"
            if tail:
                msg += f"\nLast output before timeout:\n{tail}"
            return ToolResult.error_result(
                msg,
                metadata={
                    "timed_out": True, "shell": shell.info.type.value,
                    "timeout_seconds": effective_timeout,
                    "duration_seconds": result.duration_seconds,
                    "stdout": result.stdout, "stderr": result.stderr,
                    "error_category": "TIMEOUT", **native_metadata,
                },
                exit_code=result.exit_code,
            )

        return ToolResult(
            success=result.success,
            output=result.output,
            error=result.error,
            exit_code=result.exit_code,
            truncated=result.truncated,
            metadata={
                "shell": shell.info.type.value,
                "shell_family": shell.info.family.value,
                "shell_executable": shell.info.executable,
                "duration_seconds": result.duration_seconds,
                "stdout": result.stdout,
                "stderr": result.stderr,
                **native_metadata,
            },
        )

    async def _execute_long_running(
        self,
        invocation: ToolInvocation,
        params: BashParams,
        cwd: Path,
        env: dict[str, str],
        long_running: "LongRunningInfo",
    ) -> ToolResult:
        """Start a long-running command as a persistent terminal session."""
        manager = get_terminal_manager()
        name = long_running.session_name or f"terminal-{len(manager.list_sessions()) + 1}"

        # Reuse an existing session with the same name if it's not running.
        existing = manager.get(name)
        if existing and existing.status in (
            TerminalStatus.RUNNING,
            TerminalStatus.STARTING,
        ):
            info = existing.get_status_info()
            return ToolResult.success_result(
                output=(
                    f"Terminal session '{name}' is already running "
                    f"(status: {info['status']}, pid: {info['pid']}).\n"
                    f"Command: {params.command}\n"
                    f"Ports: {', '.join(str(p) for p in info['ports']) if info['ports'] else 'none'}\n"
                    f"Use terminal_status, terminal_logs, terminal_stop to manage it."
                ),
                metadata=info,
            )

        # Stop and remove any non-running existing session to free the name.
        if existing:
            manager.remove(name)

        terminal = manager.create(
            name=name,
            command=params.command,
            cwd=cwd,
            shell_type=self.config.terminal_shell or "bash",
            auto_restart=False,
            startup_timeout=30.0,
            detach=True,
        )

        try:
            success = await terminal.start(env=env, wait_for_startup=True)
        except asyncio.CancelledError:
            # A cancelled tool must not leave the process running.
            try:
                await terminal.stop(timeout=3.0)
            finally:
                raise
        if not success:
            tail = "".join(terminal.output[-15:]).strip()
            msg = f"Failed to start terminal session '{name}'"
            if tail:
                msg += f":\n{tail}"
            return ToolResult.error_result(
                msg,
                metadata=terminal.get_status_info(),
            )

        info = terminal.get_status_info()
        lines = [
            f"Started terminal session '{name}' (session_id: {info['session_id']})",
            f"Command: {params.command}",
            f"Status: {info['status']}",
            f"PID: {info['pid']}",
        ]
        if info["ports"]:
            lines.append(f"Ports: {', '.join(str(p) for p in info['ports'])}")
        lines.append(
            "\nThe command is running in the background. Manage with: "
            "terminal_status, terminal_logs, terminal_input, terminal_stop, "
            "terminal_restart, terminal_list"
        )

        return ToolResult.success_result(
            output="\n".join(lines),
            metadata={
                **info,
                "long_running": True,
                "command_type": long_running.command_type,
            },
        )

    def _build_environment(self) -> dict[str, str]:
        env = os.environ.copy()

        bash_environment = self.config.bash_environment

        if not bash_environment.ignore_default_excludes:
            for pattern in bash_environment.exclude_patterns:
                keys_to_remove = [k for k in env.keys() if fnmatch.fnmatch(k.upper(), pattern.upper())]

                for k in keys_to_remove:
                    del env[k]

        for key, value in _NONINTERACTIVE_ENV_DEFAULTS.items():
            env.setdefault(key, value)

        if bash_environment.set_vars:
            env.update(bash_environment.set_vars)

        return env
