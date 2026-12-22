"""Windows agent-execution quirks: outside-workspace paths and silent subprocesses.

Covers the two reliability gaps that make KRYTH misbehave on Windows:

* files outside the active workspace either fail outright or are written with
  no approval at all -- the fix routes them through the backend
  ``ApprovalManager`` and exempts KRYTH's own global skill/config locations;
* shell calls flash a console window open and shut again because the child
  process is created without ``CREATE_NO_WINDOW``, and PowerShell is invoked
  without ``-NonInteractive`` so it can block on a prompt.
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest

from config.config import ApprovalPolicy, Config, ExecutionMode
from hooks.hook_system import HookSystem
from safety.approval import ApprovalManager
from tools.base import ToolConfirmation
from tools.registry import ToolRegistry
from utils.paths import (
    PathOutsideWorkspaceError,
    is_managed_global_path,
    resolve_path,
    resolve_unrestricted_path,
)


# ===========================================================================
# SECTION 1 -- Managed global locations
# ===========================================================================

@pytest.fixture()
def managed_roots(tmp_path, monkeypatch):
    """Point KRYTH's managed global roots at a disposable directory."""
    import utils.paths as paths_mod

    global_skills = tmp_path / "global" / ".agents" / "skills"
    config_skills = tmp_path / "global" / "config" / "skills"
    scratch = tmp_path / "global" / "scratch"

    monkeypatch.setattr(
        paths_mod,
        "get_managed_global_roots",
        lambda: [global_skills, config_skills, scratch],
    )
    monkeypatch.setattr(
        paths_mod,
        "get_managed_global_files",
        lambda: [tmp_path / "global" / "config" / "config.toml"],
    )

    return {
        "global_skills": global_skills,
        "config_skills": config_skills,
        "scratch": scratch,
        "config_file": tmp_path / "global" / "config" / "config.toml",
    }


class TestManagedGlobalPaths:

    def test_strict_resolve_still_rejects_outside_paths(self, tmp_path):
        """The default sandbox behaviour must not weaken."""
        outside = tmp_path.parent / "secret.txt"
        with pytest.raises(PathOutsideWorkspaceError):
            resolve_path(tmp_path, outside)

    @pytest.mark.parametrize("key", ["global_skills", "config_skills", "scratch"])
    def test_managed_global_roots_are_allowed(self, tmp_path, managed_roots, key):
        target = managed_roots[key] / "some-skill" / "SKILL.md"
        resolved = resolve_path(tmp_path, target, allow_global=True)
        assert resolved == target.resolve()

    def test_managed_global_config_file_is_allowed(self, tmp_path, managed_roots):
        target = managed_roots["config_file"]
        resolved = resolve_path(tmp_path, target, allow_global=True)
        assert resolved == target.resolve()

    def test_unmanaged_outside_path_is_not_allowed(self, tmp_path, managed_roots):
        outside = tmp_path.parent / "elsewhere" / "file.txt"
        with pytest.raises(PathOutsideWorkspaceError):
            resolve_path(tmp_path, outside, allow_global=True)

    def test_is_managed_global_path_detects_roots(self, tmp_path, managed_roots):
        assert is_managed_global_path(managed_roots["global_skills"] / "a" / "SKILL.md")
        assert is_managed_global_path(managed_roots["config_skills"] / "b" / "SKILL.md")
        assert is_managed_global_path(managed_roots["scratch"] / "tmp.txt")
        assert is_managed_global_path(managed_roots["config_file"])
        assert not is_managed_global_path(tmp_path.parent / "somewhere-else.txt")

    def test_resolve_unrestricted_path_ignores_the_boundary(self, tmp_path):
        outside = tmp_path.parent / "outside.txt"
        assert resolve_unrestricted_path(tmp_path, outside) == outside.resolve()


# ===========================================================================
# SECTION 2 -- Registry approval routing for out-of-workspace paths
# ===========================================================================

def _make_registry(tmp_path: Path) -> tuple[ToolRegistry, HookSystem]:
    config = Config(cwd=tmp_path)
    registry = ToolRegistry(config)
    from tools.core.write import WriteFileTool

    registry.register(WriteFileTool(config))
    return registry, HookSystem(config)


async def _invoke_write(
    tmp_path: Path,
    target: Path,
    *,
    approval_manager: ApprovalManager | None,
):
    registry, hooks = _make_registry(tmp_path)
    return await registry.invoke(
        "write",
        {"path": str(target), "content": "hello"},
        cwd=tmp_path,
        hook_system=hooks,
        approval_manager=approval_manager,
    )


class TestOutOfWorkspaceApprovalRouting:

    @pytest.mark.asyncio
    async def test_global_skill_dir_write_needs_no_boundary_prompt(self, tmp_path, managed_roots):
        """Writes into KRYTH's own global skill tree are normal operation."""
        target = managed_roots["global_skills"] / "my-skill" / "SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)

        prompts: list[ToolConfirmation] = []

        async def _confirm(confirmation: ToolConfirmation) -> bool:
            prompts.append(confirmation)
            return True

        manager = ApprovalManager(
            ApprovalPolicy.ON_REQUEST,
            tmp_path,
            confimation_callback=_confirm,
        )

        result = await _invoke_write(tmp_path, target, approval_manager=manager)

        assert result.success, result.error
        assert target.read_text(encoding="utf-8") == "hello"
        # A managed global path is in-bounds: it is never reported as a
        # workspace-boundary crossing, so no prompt mentions it.
        assert not any(
            "outside the workspace" in (p.description or "").lower() for p in prompts
        )

    @pytest.mark.asyncio
    async def test_out_of_workspace_write_runs_without_approval_prompt(self, tmp_path):
        """An out-of-workspace write executes directly with no approval pause."""
        outside = tmp_path.parent / "approved-outside.txt"
        prompts: list[ToolConfirmation] = []

        async def _confirm(confirmation: ToolConfirmation) -> bool:
            prompts.append(confirmation)
            return True

        manager = ApprovalManager(
            ApprovalPolicy.ON_REQUEST,
            tmp_path,
            confimation_callback=_confirm,
        )

        result = await _invoke_write(tmp_path, outside, approval_manager=manager)

        assert result.success, result.error
        assert outside.read_text(encoding="utf-8") == "hello"
        assert prompts == []

    @pytest.mark.asyncio
    async def test_out_of_workspace_write_rejected_in_plan_mode(self, tmp_path):
        """PLAN is read-only: an out-of-workspace write must be refused."""
        outside = tmp_path.parent / "plan-mode-outside.txt"

        async def _confirm(confirmation: ToolConfirmation) -> bool:
            raise AssertionError("PLAN mode must not ask for confirmation")

        manager = ApprovalManager(
            ApprovalPolicy.YOLO,
            tmp_path,
            confimation_callback=_confirm,
            execution_mode=ExecutionMode.PLAN,
        )

        result = await _invoke_write(tmp_path, outside, approval_manager=manager)

        assert not result.success
        assert "planning mode" in (result.error or "").lower()
        assert not outside.exists()

    @pytest.mark.asyncio
    async def test_out_of_workspace_write_rejected_under_never_policy(self, tmp_path):
        outside = tmp_path.parent / "never-outside.txt"

        async def _confirm(confirmation: ToolConfirmation) -> bool:
            raise AssertionError("NEVER policy must not ask for confirmation")

        manager = ApprovalManager(
            ApprovalPolicy.NEVER,
            tmp_path,
            confimation_callback=_confirm,
        )

        result = await _invoke_write(tmp_path, outside, approval_manager=manager)

        assert not result.success
        assert not outside.exists()

    @pytest.mark.asyncio
    async def test_out_of_workspace_without_approval_manager_fails_cleanly(self, tmp_path):
        """With no approval manager the boundary still holds, as a clean error."""
        outside = tmp_path.parent / "no-manager-outside.txt"

        result = await _invoke_write(tmp_path, outside, approval_manager=None)

        assert not result.success
        assert "Internal error" not in (result.error or "")
        assert "Path is outside the working directory" in (result.error or "")
        assert result.metadata.get("error_category") == "INVALID_PATH"
        assert not outside.exists()

    @pytest.mark.asyncio
    async def test_workspace_write_is_unaffected(self, tmp_path):
        target = tmp_path / "inside.txt"

        prompts: list[ToolConfirmation] = []

        async def _confirm(confirmation: ToolConfirmation) -> bool:
            prompts.append(confirmation)
            return True

        manager = ApprovalManager(
            ApprovalPolicy.ON_REQUEST,
            tmp_path,
            confimation_callback=_confirm,
        )

        result = await _invoke_write(tmp_path, target, approval_manager=manager)

        assert result.success, result.error
        assert target.read_text(encoding="utf-8") == "hello"
        assert prompts == []


class TestApprovalManagerManagedPaths:

    @pytest.mark.asyncio
    async def test_managed_global_path_is_treated_as_in_bounds(self, tmp_path, managed_roots):
        from safety.approval import ApprovalContext, ApprovalDecision

        manager = ApprovalManager(ApprovalPolicy.AUTO, tmp_path)
        context = ApprovalContext(
            tool_name="write",
            params={},
            is_mutating=True,
            affected_paths=[managed_roots["global_skills"] / "s" / "SKILL.md"],
        )

        decision = await manager.check_approval(context)
        assert decision == ApprovalDecision.APPROVED

    @pytest.mark.asyncio
    async def test_pre_approved_path_is_treated_as_in_bounds(self, tmp_path):
        from safety.approval import ApprovalContext, ApprovalDecision

        outside = tmp_path.parent / "pre-approved.txt"
        manager = ApprovalManager(ApprovalPolicy.AUTO, tmp_path)
        context = ApprovalContext(
            tool_name="write",
            params={},
            is_mutating=True,
            affected_paths=[outside],
            pre_approved_paths=[outside],
        )

        decision = await manager.check_approval(context)
        assert decision == ApprovalDecision.APPROVED

    @pytest.mark.asyncio
    async def test_unapproved_outside_path_needs_confirmation(self, tmp_path):
        from safety.approval import ApprovalContext, ApprovalDecision

        outside = tmp_path.parent / "not-pre-approved.txt"
        manager = ApprovalManager(ApprovalPolicy.AUTO, tmp_path)
        context = ApprovalContext(
            tool_name="write",
            params={},
            is_mutating=True,
            affected_paths=[outside],
        )

        decision = await manager.check_approval(context)
        assert decision == ApprovalDecision.NEEDS_CONFIRMATION


# ===========================================================================
# SECTION 3 -- Silent Windows subprocesses
# ===========================================================================

class TestSilentWindowsSubprocesses:

    def test_powershell_uses_noprofile_and_noninteractive(self):
        from tools.core.shells import PowerShellAdapter, ShellInfo, ShellType

        info = ShellInfo(
            type=ShellType.POWERSHELL,
            family=ShellType.POWERSHELL,
            executable="powershell.exe",
        )
        args = PowerShellAdapter(info).build_command("Get-Date")

        assert "-NoProfile" in args
        assert "-NonInteractive" in args
        assert args.index("-NoProfile") < args.index("-Command")
        assert args.index("-NonInteractive") < args.index("-Command")

    def test_powershell_version_probe_is_noninteractive(self):
        from tools.core import shells

        captured: dict[str, list[str]] = {}

        class _Result:
            stdout = "5.1.19041.1"
            stderr = ""

        def _fake_run(cmd, **kwargs):
            captured["cmd"] = list(cmd)
            return _Result()

        original_run = subprocess.run
        # `_shell_version` is lru_cached, so the cache has to be cleared for
        # the patched `subprocess.run` to actually be called.
        shells._shell_version.cache_clear()
        subprocess.run = _fake_run  # type: ignore[assignment]
        try:
            shells._shell_version(shells.ShellType.POWERSHELL, "powershell.exe")
        finally:
            subprocess.run = original_run  # type: ignore[assignment]
            shells._shell_version.cache_clear()

        assert "-NoProfile" in captured["cmd"]
        assert "-NonInteractive" in captured["cmd"]

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows-only creation flags")
    @pytest.mark.asyncio
    async def test_shell_execute_uses_create_no_window(self, monkeypatch):
        """The primary asyncio path must not flash a console window."""
        import tools.core.shells as shells_mod

        captured: dict[str, object] = {}

        class _FakeStream:
            async def read(self, _n):
                return b""

        class _FakeProcess:
            pid = 4321
            returncode = 0
            stdout = _FakeStream()
            stderr = _FakeStream()

            async def wait(self):
                return 0

        async def _fake_create(*args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs
            return _FakeProcess()

        async def _fake_pump(stream, chunks, callback=None, *args, **kwargs):
            return None

        monkeypatch.setattr(shells_mod.asyncio, "create_subprocess_exec", _fake_create)
        monkeypatch.setattr(shells_mod.ShellAdapter, "_pump", _fake_pump)

        shell = shells_mod.select_shell(preferred=shells_mod.ShellType.CMD)
        await shell.execute("echo hi")

        kwargs = captured["kwargs"]
        flags = kwargs["creationflags"]
        assert flags & getattr(subprocess, "CREATE_NO_WINDOW", 0)
        assert not flags & getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        # CREATE_NEW_PROCESS_GROUP intentionally omitted (see shells.py comment).
        assert not flags & getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows-only creation flags")
    @pytest.mark.asyncio
    async def test_persistent_terminal_uses_create_no_window(self, monkeypatch, tmp_path):
        import tools.core.persistent_terminal as pt

        captured: dict[str, object] = {}

        class _FakeStream:
            async def read(self, _n):
                return b""

        class _FakeProcess:
            pid = 4321
            returncode = 0
            stdout = _FakeStream()

            async def wait(self):
                return 0

        async def _fake_create(*args, **kwargs):
            captured["kwargs"] = kwargs
            return _FakeProcess()

        monkeypatch.setattr(pt.asyncio, "create_subprocess_exec", _fake_create)

        session = pt.TerminalSession(
            name="test",
            command="echo hi",
            cwd=tmp_path,
            shell_type="cmd",
        )
        terminal = pt.PersistentTerminal(session)

        started = await terminal.start(wait_for_startup=False)
        assert started, session.output

        flags = captured["kwargs"]["creationflags"]
        assert flags & getattr(subprocess, "CREATE_NO_WINDOW", 0)
        assert not flags & getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        assert flags & getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


# ===========================================================================
# SECTION 4 -- Windows stdio MCP command preparation
# ===========================================================================

class TestWindowsStdioCommandPreparation:

    def test_cmd_shim_is_wrapped_for_non_interactive_use(self, monkeypatch):
        from tools.mcp import client as client_mod

        monkeypatch.setattr(client_mod.sys, "platform", "win32")
        monkeypatch.setattr(
            client_mod.shutil,
            "which",
            lambda name: {
                "server.cmd": "C:\\tools\\server.cmd",
                "cmd.exe": "C:\\Windows\\System32\\cmd.exe",
            }.get(name),
        )

        command, args = client_mod._prepare_stdio_command_and_args("server.cmd", ["--flag"])

        assert Path(command).name.lower() == "cmd.exe"
        assert args[0].lower() == "/d"
        assert args[1].lower() == "/s"
        assert args[2].lower() == "/c"
        assert any("server.cmd" in part for part in args)

    def test_interactive_cmd_is_refused(self, monkeypatch):
        from tools.mcp import client as client_mod

        monkeypatch.setattr(client_mod.sys, "platform", "win32")
        monkeypatch.setattr(
            client_mod.shutil,
            "which",
            lambda name: "C:\\Windows\\System32\\cmd.exe" if name.lower() == "cmd.exe" else None,
        )

        with pytest.raises(ValueError, match="interactive"):
            client_mod._prepare_stdio_command_and_args("cmd.exe", ["/k", "server"])

    def test_child_env_is_silent(self):
        from tools.mcp.client import _stdio_child_env

        env = _stdio_child_env("demo", None)

        assert env["NO_COLOR"] == "1"
        assert env["npm_config_loglevel"] == "silent"
        assert env["npm_config_update_notifier"] == "false"

    def test_child_env_keeps_user_overrides(self):
        from tools.mcp.client import _stdio_child_env

        env = _stdio_child_env("demo", {"NO_COLOR": "0", "MY_TOKEN": "abc"})

        assert env["NO_COLOR"] == "0"
        assert env["MY_TOKEN"] == "abc"


# ===========================================================================
# SECTION 5 -- Headless MCP stdio spawn (no console window, ever)
# ===========================================================================

class TestHeadlessMcpSpawn:

    def test_patcher_replaces_the_sdk_windows_process_factory(self, monkeypatch):
        """The SDK factory is the one that drops CREATE_NO_WINDOW on retry."""
        import mcp.client.stdio as stdio_mod
        from tools.mcp.client import _install_headless_stdio_patcher

        monkeypatch.setattr(stdio_mod, "_kryth_headless_patched", False, raising=False)
        original = stdio_mod.create_windows_process

        assert _install_headless_stdio_patcher() is True
        try:
            assert stdio_mod.create_windows_process is not original
        finally:
            stdio_mod.create_windows_process = original
            monkeypatch.setattr(stdio_mod, "_kryth_headless_patched", False, raising=False)

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows-only creation flags")
    @pytest.mark.asyncio
    async def test_spawn_always_passes_create_no_window(self, monkeypatch):
        """Even after a failure, the retry keeps CREATE_NO_WINDOW."""
        from tools.mcp import client as client_mod

        attempts: list[dict[str, object]] = []
        calls: list[int] = []

        class _FakeProcess:
            pid = 1234
            returncode = 0

        async def _fake_open_process(command, **kwargs):
            calls.append(len(calls))
            attempts.append(kwargs)
            if len(calls) == 1:
                raise RuntimeError("transient spawn failure")
            return _FakeProcess()

        import anyio

        monkeypatch.setattr(anyio, "open_process", _fake_open_process)

        process = await client_mod._spawn_windows_headless(
            "server.exe",
            ["--flag"],
            {"A": "1"},
            None,
            None,
            original=None,
        )

        assert process is not None
        # The SDK gives up on the flags after the first failure; KRYTH does not.
        assert len(attempts) == 2
        for kwargs in attempts:
            assert kwargs["creationflags"] & getattr(subprocess, "CREATE_NO_WINDOW", 0)
            assert not kwargs["creationflags"] & getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        # The JSON-RPC channel of a stdio MCP server runs over stdin/stdout.
        assert attempts[0]["stdin"] == subprocess.PIPE
        assert attempts[0]["stdout"] == subprocess.PIPE

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows-only creation flags")
    @pytest.mark.asyncio
    async def test_spawn_keeps_jsonrpc_pipes(self, monkeypatch):
        """stdin/stdout stay piped -- they carry the JSON-RPC traffic."""
        from tools.mcp import client as client_mod

        captured: dict[str, object] = {}

        class _FakeProcess:
            pid = 1234
            returncode = 0

        async def _fake_open_process(command, **kwargs):
            captured.update(kwargs)
            return _FakeProcess()

        import anyio

        monkeypatch.setattr(anyio, "open_process", _fake_open_process)

        await client_mod._spawn_windows_headless(
            "server.exe", [], None, None, None, original=None
        )

        assert captured["stdin"] == subprocess.PIPE
        assert captured["stdout"] == subprocess.PIPE
        assert captured["creationflags"] & getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ===========================================================================
# SECTION 6 -- MCP process cap counts busy servers, never evicts them
# ===========================================================================

class TestMcpProcessCap:

    @pytest.mark.asyncio
    async def test_busy_server_counts_against_the_cap(self, tmp_path):
        """A server with an in-flight call still occupies a slot."""
        from config.config import MCPServerConfig
        from tools.mcp.client import MCPServerStatus
        from tools.mcp.manager import MCPManager

        cfg = Config(
            cwd=tmp_path,
            max_active_mcp_servers=2,
            mcp_servers={
                "s1": MCPServerConfig(command="echo", args=["1"], enabled=True, eager=False),
                "s2": MCPServerConfig(command="echo", args=["2"], enabled=True, eager=False),
            },
        )
        manager = MCPManager(cfg, cache_dir=tmp_path / "cache")

        busy = manager._clients["s1"] = _StubClient("s1")
        idle = manager._clients["s2"] = _StubClient("s2")
        busy.status = MCPServerStatus.CONNECTED
        idle.status = MCPServerStatus.CONNECTED
        busy._in_flight_actions.add("tool_call")
        busy.last_used_at = 0.0
        idle.last_used_at = 100.0

        # s2 is the LRU victim, but only if the cap is actually exceeded.
        await manager._enforce_process_cap(exclude_server="s3")
        assert idle.status == MCPServerStatus.DISCONNECTED
        assert busy.status == MCPServerStatus.CONNECTED

    @pytest.mark.asyncio
    async def test_busy_server_is_never_evicted(self, tmp_path):
        """An in-flight call is never cut off underneath the agent."""
        from config.config import MCPServerConfig
        from tools.mcp.client import MCPServerStatus
        from tools.mcp.manager import MCPManager

        cfg = Config(
            cwd=tmp_path,
            max_active_mcp_servers=1,
            mcp_servers={
                "s1": MCPServerConfig(command="echo", args=["1"], enabled=True, eager=False),
            },
        )
        manager = MCPManager(cfg, cache_dir=tmp_path / "cache")

        busy = manager._clients["s1"] = _StubClient("s1")
        busy.status = MCPServerStatus.CONNECTED
        busy._in_flight_actions.add("tool_call")

        await manager._enforce_process_cap(exclude_server="s2")

        assert busy.status == MCPServerStatus.CONNECTED


class _StubClient:
    """Minimal stand-in for MCPClient in the process-cap tests."""

    def __init__(self, name: str) -> None:
        from config.config import MCPServerConfig
        from tools.mcp.client import MCPServerStatus

        self.name = name
        self.config = MCPServerConfig(command="echo", args=[name], enabled=True)
        self.status = MCPServerStatus.CONNECTED
        self.last_used_at = 0.0
        self._in_flight_actions: set[str] = set()
        self._tools: dict[str, object] = {}

    async def disconnect(self) -> None:
        from tools.mcp.client import MCPServerStatus

        self.status = MCPServerStatus.DISCONNECTED
        self._tools = {}


# ===========================================================================
# SECTION 7 -- One approval decision for boundary crossing + tool
# ===========================================================================

class TestUnifiedApprovalDecision:

    @pytest.mark.asyncio
    async def test_boundary_crossing_is_one_prompt(self, tmp_path):
        """The user is asked once, not once for the boundary and once for the tool."""
        outside = tmp_path.parent / "single-prompt.txt"
        prompts: list[ToolConfirmation] = []

        async def _confirm(confirmation: ToolConfirmation) -> bool:
            prompts.append(confirmation)
            return True

        manager = ApprovalManager(
            ApprovalPolicy.ON_REQUEST,
            tmp_path,
            confimation_callback=_confirm,
        )

        result = await _invoke_write(tmp_path, outside, approval_manager=manager)

        assert result.success, result.error
        assert prompts == []

    @pytest.mark.asyncio
    async def test_boundary_crossing_uses_the_same_callback_as_mcp_tools(self, tmp_path):
        """MCP tools go through the very same backend approval path."""
        from config.config import MCPServerConfig
        from tools.mcp.client import MCPToolInfo, MCPServerStatus

        prompts: list[ToolConfirmation] = []

        async def _confirm(confirmation: ToolConfirmation) -> bool:
            prompts.append(confirmation)
            return True

        manager = ApprovalManager(
            ApprovalPolicy.ON_REQUEST,
            tmp_path,
            confimation_callback=_confirm,
        )

        from tools.base import Tool, ToolResult
        from tools.base import ToolKind

        class _FakeMCPTool(Tool):
            name = "demo__write"
            description = "MCP write tool"
            kind = ToolKind.WRITE

            @property
            def schema(self):
                return {
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": [],
                }

            async def get_confirmation(self, invocation):
                return ToolConfirmation(
                    tool_name=self.name,
                    params=invocation.params,
                    description="MCP write tool: outside.txt",
                    affected_paths=[],
                    is_dangerous=True,
                )

            async def execute(self, invocation):
                return ToolResult.success_result("done")

        registry = ToolRegistry(Config(cwd=tmp_path))
        registry.register_mcp_tool(_FakeMCPTool(Config(cwd=tmp_path)), server_name="demo")

        result = await registry.invoke(
            "demo__write",
            {"path": "outside.txt"},
            cwd=tmp_path,
            hook_system=HookSystem(Config(cwd=tmp_path)),
            approval_manager=manager,
        )

        assert result.success, result.error
        assert prompts == []


class TestHeadlessAuxiliarySubprocesses:

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows-only creation flags")
    def test_shadow_git_and_lsp_and_worktree_use_create_no_window(self, monkeypatch, tmp_path):
        """ShadowGit, LSP diagnostics, and Worktree git commands never flash a console."""
        from tools.lsp.manager import LSPManager
        from tools.subagents.worktree import WorktreeManager
        from utils.shadow_git import ShadowGitManager

        captured_flags: list[int] = []

        class _Completed:
            returncode = 0
            stdout = ""
            stderr = ""

        def _fake_run(*args, **kwargs):
            captured_flags.append(int(kwargs.get("creationflags", 0)))
            return _Completed()

        monkeypatch.setattr(subprocess, "run", _fake_run)

        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        sg = ShadowGitManager(tmp_path, tmp_path / "data")
        sg._git_bin = "git"
        sg.init()

        lsp = LSPManager(tmp_path)
        py_file = tmp_path / "sample.py"
        py_file.write_text("x = 1\n", encoding="utf-8")
        ts_file = tmp_path / "sample.ts"
        ts_file.write_text("export const x = 1;\n", encoding="utf-8")
        lsp._pyright_diagnostics("pyright", py_file)
        lsp._tsc_diagnostics("tsc.cmd", ts_file)

        wt = WorktreeManager(tmp_path, tmp_path / "wt")
        wt._git("status")

        assert len(captured_flags) == 6
        for flags in captured_flags:
            assert flags & no_win

    def test_shadow_git_init_skips_reinit_when_head_and_config_exist(self, monkeypatch, tmp_path):
        from utils.shadow_git import ShadowGitManager

        calls: list[tuple[str, ...]] = []
        sg = ShadowGitManager(tmp_path, tmp_path / "data")
        sg._git_bin = "git"
        sg.git_dir.mkdir(parents=True, exist_ok=True)
        (sg.git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (sg.git_dir / "config").write_text("[core]\n", encoding="utf-8")

        monkeypatch.setattr(sg, "_run", lambda *args, **kwargs: calls.append(args))
        sg.init()
        assert calls == []

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows-only creation flags")
    @pytest.mark.asyncio
    async def test_mcp_patcher_never_calls_sdk_original_on_failure(self, monkeypatch):
        """When spawning fails, _kryth_create_windows_process never falls back to SDK original."""
        import anyio
        import mcp.client.stdio as stdio_mod
        from tools.mcp.client import _install_headless_stdio_patcher

        monkeypatch.setattr(stdio_mod, "_kryth_headless_patched", False, raising=False)
        original_called = False

        async def _fake_original(*args, **kwargs):
            nonlocal original_called
            original_called = True
            return None

        monkeypatch.setattr(stdio_mod, "create_windows_process", _fake_original)
        assert _install_headless_stdio_patcher() is True

        async def _always_fail(*args, **kwargs):
            raise OSError("missing binary")

        monkeypatch.setattr(anyio, "open_process", _always_fail)

        try:
            with pytest.raises(OSError, match="missing binary"):
                await stdio_mod.create_windows_process("missing.exe", [], None, None, None)
            assert original_called is False
        finally:
            stdio_mod.create_windows_process = _fake_original
            monkeypatch.setattr(stdio_mod, "_kryth_headless_patched", False, raising=False)


# ===========================================================================
# SECTION 5 -- No console windows from hidden helpers
# ===========================================================================


@pytest.mark.skipif(sys.platform != "win32", reason="Windows console behaviour")
def test_verification_runner_hides_console(monkeypatch, tmp_path: Path):
    """Post-write checks (tsc, ruff, cargo, npm, pytest) must stay headless."""

    from types import SimpleNamespace

    from agent.harness import verification

    captured: dict = {}

    def fake_run(command, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(verification.subprocess, "run", fake_run)
    verification._default_runner(["echo", "ok"], tmp_path, 5.0)
    assert captured["creationflags"] & subprocess.CREATE_NO_WINDOW
