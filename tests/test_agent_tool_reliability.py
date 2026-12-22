"""Regression and reliability tests for KRYTH agent tools, recovery, and orchestration."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from config.config import Config
from hooks.hook_system import HookSystem
from tools.base import ToolInvocation, ToolKind, ToolResult
from tools.core.agent_self_test import run_agent_self_test
from tools.core.error_recovery import ErrorCategory, ErrorRecoveryEngine
from tools.core.shells import ShellType, detect_command_shell_conflict
from tools.core.test_runner import TestRunnerTool
from tools.mcp.manager import MCPManager
from tools.memory.memory import MemoryTool
from tools.registry import ToolRegistry
from tools.subagents.subagents import ParallelSubagentTool, SubAgentTool, CODEBASE_INVESTIGATOR


def test_error_recovery_regex_and_priority():
    engine = ErrorRecoveryEngine()

    assert engine.classify("TimeoutError: timed out after 30s").category == ErrorCategory.TIMEOUT_ERROR
    assert (
        engine.classify("The token '&&' is not a valid statement separator in this version of PowerShell.").category
        == ErrorCategory.SHELL_MISMATCH
    )
    assert engine.classify("Package foo not found in manifest").category == ErrorCategory.DEPENDENCY_ERROR
    assert engine.classify("API version incompatible with runtime").category == ErrorCategory.API_INCOMPATIBILITY
    assert engine.classify("Directory does not exist: /tmp/nope").category == ErrorCategory.RESOURCE_NOT_FOUND
    assert engine.classify("RETRY_BLOCKED: identical call already failed").category == ErrorCategory.DUPLICATE_INVOCATION


def test_shell_conflict_detects_ampersand_in_powershell_5():
    conflict_5 = detect_command_shell_conflict("mkdir foo && echo ok", ShellType.POWERSHELL, "5.1.19041")
    assert conflict_5 is not None
    assert "SHELL_MISMATCH" in conflict_5

    conflict_or = detect_command_shell_conflict("cmd1 || cmd2", ShellType.POWERSHELL, "5.1.19041")
    assert conflict_or is not None
    assert "SHELL_MISMATCH" in conflict_or

    # Quoted && must not be flagged.
    assert detect_command_shell_conflict("Write-Output 'a && b'", ShellType.POWERSHELL, "5.1.19041") is None

    # PowerShell 7+ supports && natively.
    assert detect_command_shell_conflict("mkdir foo && echo ok", ShellType.POWERSHELL, "7.4.0") is None


@pytest.mark.asyncio
async def test_duplicate_failed_invocation_is_blocked_but_changes_and_reads_pass(tmp_path: Path):
    cfg = Config(cwd=tmp_path)
    reg = ToolRegistry(cfg)
    hooks = HookSystem(cfg)

    from tools.core.directories import ListDirectoriesTool
    reg.register(ListDirectoriesTool(cfg))

    # Create a real directory to verify successful repeated reads remain allowed.
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    ok1 = await reg.invoke("list_directories", {"path": "real"}, cwd=tmp_path, hook_system=hooks)
    ok2 = await reg.invoke("list_directories", {"path": "real"}, cwd=tmp_path, hook_system=hooks)
    assert ok1.success and ok2.success
    assert "execution_id" in ok1.metadata
    assert "duration_ms" in ok1.metadata

    # Identical failing call: second attempt must be blocked as RETRY_BLOCKED.
    fail1 = await reg.invoke("list_directories", {"path": "missing_dir"}, cwd=tmp_path, hook_system=hooks)
    fail2 = await reg.invoke("list_directories", {"path": "missing_dir"}, cwd=tmp_path, hook_system=hooks)
    assert not fail1.success
    assert not fail2.success
    assert fail2.metadata.get("retry_blocked") is True
    assert fail2.metadata.get("error_category") == ErrorCategory.DUPLICATE_INVOCATION.value

    # Changed arguments must NOT be blocked.
    diff_call = await reg.invoke("list_directories", {"path": "real"}, cwd=tmp_path, hook_system=hooks)
    assert diff_call.success

    # Clearing failure history after environment recovery allows retry.
    reg.clear_failure_history("list_directories")
    retry_after_clear = await reg.invoke("list_directories", {"path": "missing_dir"}, cwd=tmp_path, hook_system=hooks)
    assert not retry_after_clear.success
    assert not retry_after_clear.metadata.get("retry_blocked")


@pytest.mark.asyncio
async def test_memory_crud_verified_and_case_insensitive(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("tools.memory.memory.get_data_dir", lambda: tmp_path)
    cfg = Config(cwd=tmp_path)
    tool = MemoryTool(cfg)

    res_set = await tool.execute(ToolInvocation(params={"action": "SET", "key": "k_test", "value": "hello"}, cwd=tmp_path))
    assert res_set.success
    assert res_set.verification.get("verified") is True

    res_get = await tool.execute(ToolInvocation(params={"action": "GET", "key": "k_test"}, cwd=tmp_path))
    assert res_get.success and "hello" in res_get.output
    assert res_get.metadata.get("found") is True

    res_list = await tool.execute(ToolInvocation(params={"action": "LIST"}, cwd=tmp_path))
    assert res_list.success and "k_test" in res_list.output

    res_del = await tool.execute(ToolInvocation(params={"action": "DELETE", "key": "k_test"}, cwd=tmp_path))
    assert res_del.success
    assert res_del.verification.get("verified") is True

    # Idempotent delete when already absent.
    res_del2 = await tool.execute(ToolInvocation(params={"action": "delete", "key": "k_test"}, cwd=tmp_path))
    assert res_del2.success
    assert res_del2.metadata.get("deleted") is False

    res_absent = await tool.execute(ToolInvocation(params={"action": "get", "key": "k_test"}, cwd=tmp_path))
    assert res_absent.success
    assert res_absent.metadata.get("found") is False


def test_test_runner_detects_monorepo_workspaces():
    repo_root = Path(__file__).resolve().parent.parent
    cfg = Config(cwd=repo_root)
    runner = TestRunnerTool(cfg)

    py_eco, py_fw, _ = runner._detect(repo_root, ["tests/test_windows_path.py"])
    assert py_eco == "python" and py_fw == "pytest"

    ts_eco, ts_fw, _ = runner._detect(repo_root, ["apps/desktop/src/services/browserLayout.test.ts"])
    assert ts_eco == "javascript" and ts_fw == "vitest"


@pytest.mark.asyncio
async def test_parallel_subagents_partial_and_all_failed_aggregation(tmp_path: Path):
    cfg = Config(cwd=tmp_path)
    tool = ParallelSubagentTool(cfg)

    async def fake_execute_partial(self, invocation: ToolInvocation):
        if "FAIL_ME" in invocation.params.get("goal", ""):
            return ToolResult.error_result("Simulated failure")
        return ToolResult.success_result("Simulated success")

    with patch.object(SubAgentTool, "execute", fake_execute_partial):
        res = await tool.execute(
            ToolInvocation(
                params={
                    "tasks": [
                        {"name": "t1", "goal": "OK task", "subagent": "codebase_investigator"},
                        {"name": "t2", "goal": "FAIL_ME task", "subagent": "codebase_investigator"},
                    ],
                    "max_parallel": 2,
                },
                cwd=tmp_path,
            )
        )
    assert res.success is True
    assert res.metadata["status"] == "partial"
    assert res.metadata["completed"] == 1
    assert res.metadata["failed"] == 1

    async def fake_execute_all_fail(self, invocation: ToolInvocation):
        return ToolResult.error_result("Simulated failure")

    with patch.object(SubAgentTool, "execute", fake_execute_all_fail):
        res_all_fail = await tool.execute(
            ToolInvocation(
                params={
                    "tasks": [
                        {"name": "t1", "goal": "fail 1", "subagent": "codebase_investigator"},
                        {"name": "t2", "goal": "fail 2", "subagent": "codebase_investigator"},
                    ],
                },
                cwd=tmp_path,
            )
        )
    assert res_all_fail.success is False
    assert res_all_fail.metadata["status"] == "failed"
    assert res_all_fail.metadata["failed"] == 2


@pytest.mark.asyncio
async def test_agent_self_test_count_integrity_and_cleanup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("tools.memory.memory.get_data_dir", lambda: tmp_path / "mem")
    report = await run_agent_self_test(tmp_path)
    counts = report.counts()
    assert counts["FAIL"] == 0
    assert (
        counts["PASS"]
        + counts["FAIL"]
        + counts["BLOCKED"]
        + counts["UNTESTED"]
        + counts["NOT_APPLICABLE"]
        == counts["TOTAL"]
    )
    assert report.cleanup.get("temp_dir_removed") is True
    assert report.cleanup.get("memory_key_removed") is True
    assert not (tmp_path / ".kryth" / "agent-test-temp").exists()
