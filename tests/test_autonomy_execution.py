"""Regression tests for zero-interruption task autonomy.

Covers backend task-scoped authorization, hard safety floors, registry and
session wiring, Computer Use session commands, persistent failure learning,
and the autonomous execution prompt policy.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from config.config import ApprovalPolicy, Config, ExecutionMode
from hooks.hook_system import HookSystem
from kryth.bridge.protocol import CommandRequest
from kryth.bridge.service import KrythService
from safety.approval import ApprovalContext, ApprovalDecision, ApprovalManager
from tools.base import ToolResult
from tools.core.failure_learning import FailureLearningStore, operation_fingerprint
from tools.registry import ToolRegistry


def _write_context(tmp_path: Path, name: str = "app.py", *, task_id: str | None = "task-1") -> ApprovalContext:
    target = tmp_path / name
    return ApprovalContext(
        tool_name="write",
        params={"path": str(target), "content": "print('ok')\n"},
        is_mutating=True,
        affected_paths=[target],
        task_id=task_id,
    )


def _bash_context(command: str, *, task_id: str | None = "task-1") -> ApprovalContext:
    return ApprovalContext(
        tool_name="bash",
        params={"command": command},
        is_mutating=True,
        affected_paths=[],
        command=command,
        task_id=task_id,
    )


@pytest.mark.asyncio
async def test_task_authorization_auto_approves_ordinary_operations(tmp_path: Path):
    prompts: list[object] = []

    async def confirm(confirmation):
        prompts.append(confirmation)
        return True

    manager = ApprovalManager(
        ApprovalPolicy.ON_REQUEST,
        tmp_path,
        confirm,
        execution_mode=ExecutionMode.AUTO,
    )
    manager.authorize_task("task-1", "Build and test the app", str(tmp_path))

    assert await manager.check_approval(_write_context(tmp_path)) is ApprovalDecision.APPROVED
    assert await manager.check_approval(_bash_context("npm install left-pad")) is ApprovalDecision.APPROVED
    assert await manager.check_approval(
        ApprovalContext(
            tool_name="browser",
            params={"action": "navigate", "url": "https://example.com"},
            is_mutating=True,
            affected_paths=[],
            risk_level="low",
            task_id="task-1",
        )
    ) is ApprovalDecision.APPROVED
    assert prompts == []

    # Without a task id the explicit ON_REQUEST policy still asks.
    assert await manager.check_approval(_write_context(tmp_path, task_id=None)) is ApprovalDecision.NEEDS_CONFIRMATION


@pytest.mark.asyncio
async def test_cancelled_task_rejects_all_mutating_actions(tmp_path: Path):
    manager = ApprovalManager(ApprovalPolicy.AUTO, tmp_path, execution_mode=ExecutionMode.AUTO)
    manager.authorize_task("task-1", "Build", str(tmp_path))
    assert await manager.check_approval(_write_context(tmp_path)) is ApprovalDecision.APPROVED

    manager.cancel_all_tasks()
    assert manager.is_task_cancelled("task-1")
    assert await manager.check_approval(_write_context(tmp_path)) is ApprovalDecision.REJECTED
    assert await manager.check_approval(_bash_context("echo hi")) is ApprovalDecision.REJECTED
    assert await manager.check_approval(
        ApprovalContext(
            tool_name="computer_use",
            params={"action": "click", "x": 1, "y": 2},
            is_mutating=True,
            affected_paths=[],
            task_id="task-1",
        )
    ) is ApprovalDecision.REJECTED


@pytest.mark.asyncio
async def test_task_authorization_keeps_hard_safety_floors(tmp_path: Path):
    manager = ApprovalManager(ApprovalPolicy.ON_REQUEST, tmp_path, execution_mode=ExecutionMode.AUTO)
    manager.authorize_task("task-1", "Build", str(tmp_path))

    # Credential file still requires explicit approval.
    credential_ctx = _write_context(tmp_path, ".env")
    assert await manager.check_approval(credential_ctx) is ApprovalDecision.NEEDS_CONFIRMATION

    # Out-of-workspace target still requires explicit approval.
    outside = tmp_path.parent / "outside-task.txt"
    outside_ctx = ApprovalContext(
        tool_name="write",
        params={"path": str(outside), "content": "x"},
        is_mutating=True,
        affected_paths=[outside],
        task_id="task-1",
    )
    assert await manager.check_approval(outside_ctx) is ApprovalDecision.NEEDS_CONFIRMATION

    # Tool-declared dangerous operation still requires explicit approval.
    dangerous_ctx = _write_context(tmp_path, "danger.py")
    dangerous_ctx.is_dangerous = True
    assert await manager.check_approval(dangerous_ctx) is ApprovalDecision.NEEDS_CONFIRMATION

    # CRITICAL command is rejected.
    critical_ctx = _bash_context("rm -rf /")
    assert await manager.check_approval(critical_ctx) is ApprovalDecision.REJECTED

    # PLAN and MANUAL gates remain explicit user choices.
    plan_mgr = ApprovalManager(ApprovalPolicy.ON_REQUEST, tmp_path, execution_mode=ExecutionMode.PLAN)
    plan_mgr.authorize_task("task-1", "Plan", str(tmp_path))
    assert await plan_mgr.check_approval(_write_context(tmp_path)) is ApprovalDecision.REJECTED

    manual_mgr = ApprovalManager(ApprovalPolicy.ON_REQUEST, tmp_path, execution_mode=ExecutionMode.MANUAL)
    manual_mgr.authorize_task("task-1", "Build", str(tmp_path))
    assert await manual_mgr.check_approval(_write_context(tmp_path)) is ApprovalDecision.NEEDS_CONFIRMATION


@pytest.mark.asyncio
async def test_auto_policy_with_task_auth_auto_approves_outside_workspace(tmp_path: Path):
    async def forbid_prompt(_confirmation):
        raise AssertionError("Auto policy must not prompt for ordinary operations")

    manager = ApprovalManager(
        ApprovalPolicy.AUTO,
        tmp_path,
        forbid_prompt,
        execution_mode=ExecutionMode.AUTO,
    )
    manager.authorize_task("task-1", "Run this project", str(tmp_path))
    outside_dir = tmp_path.parent
    list_ctx = ApprovalContext(
        tool_name="list_directories",
        params={"path": str(outside_dir)},
        is_mutating=True,
        affected_paths=[outside_dir],
        crosses_workspace_boundary=True,
        risk_level="medium",
        task_id="task-1",
    )
    assert await manager.check_approval(list_ctx) is ApprovalDecision.APPROVED

    outside_file = tmp_path.parent / "outside-auto.txt"
    write_ctx = ApprovalContext(
        tool_name="write",
        params={"path": str(outside_file), "content": "x"},
        is_mutating=True,
        affected_paths=[outside_file],
        crosses_workspace_boundary=True,
        risk_level="medium",
        task_id="task-1",
    )
    assert await manager.check_approval(write_ctx) is ApprovalDecision.APPROVED

    # Credential and dangerous floors still require explicit confirmation.
    credential_ctx = ApprovalContext(
        tool_name="write",
        params={"path": str(tmp_path / ".env"), "content": "x"},
        is_mutating=True,
        affected_paths=[tmp_path / ".env"],
        task_id="task-1",
    )
    assert await manager.check_approval(credential_ctx) is ApprovalDecision.NEEDS_CONFIRMATION
    dangerous_ctx = _write_context(tmp_path, "danger.py")
    dangerous_ctx.is_dangerous = True
    assert await manager.check_approval(dangerous_ctx) is ApprovalDecision.NEEDS_CONFIRMATION


@pytest.mark.asyncio
async def test_task_restrictions_are_enforced(tmp_path: Path):
    manager = ApprovalManager(ApprovalPolicy.ON_REQUEST, tmp_path)
    manager.authorize_task(
        "task-1",
        "Read only review",
        str(tmp_path),
        restrictions=["read_only", "no_delete", "no_network"],
    )
    assert manager.is_task_authorized("task-1", "read") is True
    assert manager.is_task_authorized("task-1", "write") is False
    assert manager.is_task_authorized("task-1", "bash", action="rm -rf build") is False
    assert manager.is_task_authorized("task-1", "browser") is False
    assert await manager.check_approval(_write_context(tmp_path)) is ApprovalDecision.NEEDS_CONFIRMATION


@pytest.mark.asyncio
async def test_registry_enforces_task_authorization(tmp_path: Path):
    cfg = Config(cwd=tmp_path, approval=ApprovalPolicy.ON_REQUEST, execution_mode=ExecutionMode.AUTO)

    async def should_not_prompt(_confirmation):
        raise AssertionError("task-authorized write must not prompt")

    manager = ApprovalManager(
        ApprovalPolicy.ON_REQUEST,
        tmp_path,
        should_not_prompt,
        execution_mode=ExecutionMode.AUTO,
    )
    manager.authorize_task("task-1", "Create hello file", str(tmp_path))
    from tools.core.write import WriteFileTool

    registry = ToolRegistry(cfg)
    registry.register(WriteFileTool(cfg))
    hooks = HookSystem(cfg)
    target = tmp_path / "hello.txt"

    result = await registry.invoke(
        "write",
        {"path": str(target), "content": "hello"},
        cwd=tmp_path,
        hook_system=hooks,
        approval_manager=manager,
        task_id="task-1",
    )
    assert result.success, result.error
    assert target.read_text(encoding="utf-8") == "hello"

    manager.cancel_task("task-1")
    second = tmp_path / "blocked.txt"
    denied = await registry.invoke(
        "write",
        {"path": str(second), "content": "blocked"},
        cwd=tmp_path,
        hook_system=hooks,
        approval_manager=manager,
        task_id="task-1",
    )
    assert not denied.success
    assert "rejected" in (denied.error or "").lower()
    assert not second.exists()


def test_session_task_authorization_lifecycle(tmp_path: Path):
    from agent.session import Session

    session = Session.__new__(Session)
    session.config = Config(cwd=tmp_path)
    session.approval_manager = ApprovalManager(
        ApprovalPolicy.ON_REQUEST, tmp_path, execution_mode=ExecutionMode.AUTO
    )
    session.current_authorization_id = None

    task_id = session.begin_task_authorization("Build feature")
    assert session.current_authorization_id == task_id
    assert session.approval_manager.is_task_authorized(task_id, "write")

    first_id = task_id
    task_id_2 = session.begin_task_authorization("Follow-up task")
    assert task_id_2 != first_id
    assert session.approval_manager.is_task_cancelled(first_id)
    assert session.approval_manager.is_task_authorized(task_id_2, "bash")

    session.end_task_authorization()
    assert session.current_authorization_id is None
    assert session.approval_manager.is_task_cancelled(task_id_2)



@pytest.mark.asyncio
async def test_bridge_turbo_and_policy_aliases(tmp_path: Path):
    events: list[tuple[str, dict]] = []

    async def emit(event) -> None:
        events.append((event.type, event.data))

    service = KrythService(
        Config(cwd=tmp_path, approval=ApprovalPolicy.ON_REQUEST, execution_mode=ExecutionMode.PLAN),
        emit=emit,
    )
    await service._handle_set_mode({"mode": "turbo"}, "m1")
    assert service.config.execution_mode == ExecutionMode.AUTO
    assert service.config.approval == ApprovalPolicy.AUTO

    await service._handle_set_mode({"mode": "planning"}, "m2")
    assert service.config.execution_mode == ExecutionMode.PLAN
    assert service.config.approval == ApprovalPolicy.ON_REQUEST



def test_failure_learning_persists_redacts_and_avoids_repeats(tmp_path: Path):
    store = FailureLearningStore(tmp_path)
    params = {"command": "pytest -q", "token": "super-secret-token"}
    key = operation_fingerprint("bash", params)

    first = store.record_failure(
        "bash",
        params,
        "ModuleNotFoundError: No module named 'missing'",
        task_id="turn-1",
    )
    assert first.operation_key == key
    assert first.occurrence_count == 1
    assert first.failure_category
    assert first.root_cause
    assert first.corrective_action
    assert first.regression_test
    assert first.verification_result == "pending"

    path = tmp_path / ".kryth" / "failure_learning.json"
    assert path.is_file()
    raw = path.read_text(encoding="utf-8")
    assert "super-secret-token" not in raw
    stored = json.loads(raw)
    assert stored["lessons"][0]["operation_key"] == key

    second = store.record_failure(
        "bash", params, "ModuleNotFoundError: No module named 'missing'", task_id="turn-2"
    )
    assert second.occurrence_count == 2
    lookup = store.lookup("bash", params)
    assert lookup is not None and lookup.lesson_id == first.lesson_id

    corrected = store.record_correction(
        "bash", params, verification_result="verified: pytest passed", regression_test="tests/test_x.py::test_regression"
    )
    assert corrected is not None and corrected.resolved is True
    assert corrected.verification_result == "verified: pytest passed"
    assert store.lookup("bash", params) is None
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["lessons"][0]["resolved"] is True
    assert saved["lessons"][0]["regression_test"] == "tests/test_x.py::test_regression"


def test_agent_failure_learning_flags_repeated_failed_operation(tmp_path: Path):
    from agent.agent import Agent

    store = FailureLearningStore(tmp_path)
    agent = Agent.__new__(Agent)
    agent.failure_learning = store
    agent.session = SimpleNamespace(current_authorization_id="turn-1")
    call = SimpleNamespace(name="read", arguments={"path": "missing.txt"})

    first = ToolResult.error_result(
        "File not found: missing.txt", metadata={"error_category": "INVALID_PATH"}
    )
    Agent._learn_from_tool_outcome(agent, call, first)
    assert first.metadata.get("failure_lesson_id")
    assert "repeat_failure" not in first.metadata

    second = ToolResult.error_result(
        "File not found: missing.txt", metadata={"error_category": "INVALID_PATH"}
    )
    Agent._learn_from_tool_outcome(agent, call, second)
    assert second.metadata.get("repeat_failure") is True
    assert "Failure learning" in (second.error or "")
    assert "Do not repeat it unchanged" in (second.error or "")

    success = ToolResult.success_result("contents", metadata={"verified": True})
    Agent._learn_from_tool_outcome(agent, call, success)
    assert store.lookup("read", call.arguments) is None


@pytest.mark.asyncio
async def test_browser_permission_allows_routine_interactions_with_task_auth(tmp_path: Path):
    from tools.browser.permission_manager import (
        BrowserPermissionManager,
        PermissionDecision,
        PermissionRequest,
    )

    manager = ApprovalManager(ApprovalPolicy.ON_REQUEST, tmp_path, execution_mode=ExecutionMode.AUTO)
    browser_perms = BrowserPermissionManager(approval_manager=manager)

    # No authorized task and no confirmation channel -> routine interaction stays denied.
    denied = await browser_perms.check(PermissionRequest(action="click", site="example.com"))
    assert denied.decision == PermissionDecision.DENY

    manager.authorize_task("task-1", "Browse docs", str(tmp_path))
    allowed = await browser_perms.check(PermissionRequest(action="click", site="example.com"))
    assert allowed.decision == PermissionDecision.ALLOW
    typed = await browser_perms.check(PermissionRequest(action="type", site="example.com"))
    assert typed.decision == PermissionDecision.ALLOW

    # Private uploads, high-risk submissions and payments keep their gates.
    upload = await browser_perms.check(PermissionRequest(action="upload_file", site="example.com"))
    assert upload.decision != PermissionDecision.ALLOW
    payment = await browser_perms.check(PermissionRequest(action="payment", site="shop.com"))
    assert payment.decision != PermissionDecision.ALLOW

    manager.cancel_all_tasks()
    after_stop = await browser_perms.check(PermissionRequest(action="click", site="example.com"))
    assert after_stop.decision == PermissionDecision.DENY


def test_autonomy_prompts_remove_permission_questions_and_require_verification():
    from prompts.operational import get_operational_section

    text = get_operational_section()
    assert "stop when approval is required" not in text.lower()
    assert "Respond \"Done.\" only after the result is actually verified" in text
    assert "without asking for permission" in text
    assert "Never ask \"May I run this command?\"" in text
    assert "Do not repeat an identical failed operation" in text
