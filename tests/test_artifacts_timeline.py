"""Artifact-driven timeline: task attribution, plan gate, artifact persistence."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent.events import AgentEvent, AgentEventType
from config.config import Config, ExecutionMode
from tools.base import ToolInvocation
from tools.core.artifacts import (
    RequestPlanReviewTool,
    UpdateArtifactTool,
    artifact_disk_path,
    parse_task_checklist,
    parse_walkthrough_metadata,
)


# ---------------------------------------------------------------------------
# Checklist parsing / task identity
# ---------------------------------------------------------------------------


def test_task_checklist_marks_in_progress_item():
    markdown = """# Task
- [x] Inspect the repository
- [/] Refactor the timeline store
- [ ] Add regression tests
"""
    items, active_id, active_label = parse_task_checklist(markdown)
    assert [item["status"] for item in items] == ["completed", "in_progress", "pending"]
    assert active_id == items[1]["id"]
    assert active_label == "Refactor the timeline store"


def test_task_ids_are_stable_across_marker_changes():
    """A step keeps its id as it moves [ ] -> [/] -> [x]."""
    pending = parse_task_checklist("- [ ] Wire the composer")[0][0]["id"]
    active = parse_task_checklist("- [/] Wire the composer")[0][0]["id"]
    done = parse_task_checklist("- [x] Wire the composer")[0][0]["id"]
    assert pending == active == done


def test_duplicate_labels_get_distinct_ids():
    items, _, _ = parse_task_checklist("- [ ] Same label\n- [ ] Same label\n")
    assert items[0]["id"] != items[1]["id"]


def test_artifact_path_is_session_scoped(tmp_path: Path):
    path = artifact_disk_path(tmp_path, "abc-123", "task")
    assert path == tmp_path / ".kryth" / "artifacts" / "abc-123" / "task.md"


def test_walkthrough_verification_metadata():
    passed = parse_walkthrough_metadata("Ran `pytest`: 42 passed in 3.1s")
    failed = parse_walkthrough_metadata("Verification failed: 2 failed, 40 passed")
    assert passed["tests_passed"] is True
    assert failed["tests_passed"] is False


# ---------------------------------------------------------------------------
# update_artifact tool
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_artifact_writes_file_and_reports_active_task(tmp_path: Path):
    config = Config(cwd=tmp_path)
    tool = UpdateArtifactTool(config)
    seen: list[dict] = []

    async def on_updated(meta: dict) -> None:
        seen.append(meta)

    tool.set_session_hooks(lambda: "sess-1", on_updated)

    result = await tool.execute(
        ToolInvocation(
            params={
                "artifact_type": "task",
                "content": "- [x] one\n- [/] two\n- [ ] three\n",
                "title": "Task Checklist",
            },
            cwd=tmp_path,
        )
    )

    target = tmp_path / ".kryth" / "artifacts" / "sess-1" / "task.md"
    assert target.is_file()
    assert "- [/] two" in target.read_text(encoding="utf-8")
    assert result.success is True
    assert result.metadata["artifact_type"] == "task"
    assert result.metadata["active_task_label"] == "two"
    assert seen and seen[0]["active_task_label"] == "two"
    assert result.metadata["relative_path"].endswith("task.md")


@pytest.mark.asyncio
async def test_update_artifact_is_not_mutating(tmp_path: Path):
    """Artifacts must be writable in Planning mode before code approval."""
    tool = UpdateArtifactTool(Config(cwd=tmp_path))
    assert tool.is_mutating({"artifact_type": "task", "content": "- [ ] x"}) is False


# ---------------------------------------------------------------------------
# Task-scoped tool attribution
# ---------------------------------------------------------------------------


def _agent_with_active_task(active: str | None):
    from agent.agent import Agent

    agent = Agent.__new__(Agent)
    agent.session = SimpleNamespace(active_task_id=active)
    return agent


def test_tool_events_carry_active_task_id():
    agent = _agent_with_active_task("task-abc")
    start = AgentEvent.tool_call_start("c1", "bash", {"command": "ls"})
    enriched = agent._attribute_to_active_task(start)
    assert enriched.data["task_id"] == "task-abc"

    complete = AgentEvent.tool_call_complete(
        "c1", "bash", __import__("tools.base", fromlist=["ToolResult"]).ToolResult.success_result("ok")
    )
    assert agent._attribute_to_active_task(complete).data["task_id"] == "task-abc"


def test_non_tool_events_are_untouched():
    agent = _agent_with_active_task("task-abc")
    event = AgentEvent.text_delta("hello")
    assert "task_id" not in agent._attribute_to_active_task(event).data


def test_pre_checklist_traces_get_default_id():
    """Exploration before task.md exists is tagged 'default', not dropped."""
    agent = _agent_with_active_task(None)
    event = AgentEvent.tool_call_start("c1", "bash", {})
    assert agent._attribute_to_active_task(event).data["task_id"] == "default"


# ---------------------------------------------------------------------------
# Planning-mode gate
# ---------------------------------------------------------------------------


class _FakeSession:
    """Minimal Session surface used by the plan-review tool."""

    def __init__(self, mode: ExecutionMode, plan: dict | None = None):
        self.execution_mode = mode
        self.artifacts = {"implementation_plan": plan} if plan else {}
        self.session_id = "sess-1"
        self.requests: list[dict] = []
        self.response: dict = {"approved": True, "action": "plan_approved", "comments": []}

    async def request_plan_review(self, **kwargs):
        self.requests.append(kwargs)
        return self.response


def _plan_tool(session: _FakeSession, mode: ExecutionMode) -> RequestPlanReviewTool:
    tool = RequestPlanReviewTool(Config(cwd=Path.cwd()))
    tool.set_session_hooks(
        requester=session.request_plan_review,
        mode_provider=lambda: mode,
        artifact_provider=lambda t: session.artifacts.get(t),
        session_id_provider=lambda: session.session_id,
    )
    return tool


@pytest.mark.asyncio
async def test_planning_mode_halts_until_approved():
    session = _FakeSession(
        ExecutionMode.PLAN,
        {"content": "## Plan\n[NEW] a.py", "relative_path": ".kryth/artifacts/sess-1/implementation_plan.md"},
    )
    tool = _plan_tool(session, ExecutionMode.PLAN)
    result = await tool.execute(
        ToolInvocation(params={"summary": "Refactor timeline"}, cwd=Path.cwd())
    )
    assert len(session.requests) == 1
    assert session.requests[0]["summary"] == "Refactor timeline"
    assert result.success is True
    assert result.metadata["approved"] is True
    assert result.metadata["action"] == "plan_approved"


@pytest.mark.asyncio
async def test_planning_mode_blocks_on_comments_without_approval():
    session = _FakeSession(
        ExecutionMode.PLAN,
        {"content": "[MODIFY] b.py", "relative_path": ".kryth/artifacts/sess-1/implementation_plan.md"},
    )
    session.response = {
        "approved": False,
        "action": "plan_commented",
        "comments": [{"line": 4, "comment": "Handle the empty case"}],
    }
    tool = _plan_tool(session, ExecutionMode.PLAN)
    result = await tool.execute(ToolInvocation(params={"summary": "x"}, cwd=Path.cwd()))
    assert result.metadata["approved"] is False
    assert "Handle the empty case" in result.output


@pytest.mark.asyncio
async def test_fast_mode_bypasses_the_gate():
    session = _FakeSession(
        ExecutionMode.AUTO,
        {"content": "[NEW] a.py", "relative_path": ".kryth/artifacts/sess-1/implementation_plan.md"},
    )
    tool = _plan_tool(session, ExecutionMode.AUTO)
    result = await tool.execute(ToolInvocation(params={"summary": "x"}, cwd=Path.cwd()))
    assert session.requests == []
    assert result.metadata["bypassed"] is True


@pytest.mark.asyncio
async def test_gate_requires_an_implementation_plan():
    session = _FakeSession(ExecutionMode.PLAN)
    tool = _plan_tool(session, ExecutionMode.PLAN)
    result = await tool.execute(ToolInvocation(params={"summary": "x"}, cwd=Path.cwd()))
    assert result.success is False
    assert "implementation_plan.md" in (result.error or "")


@pytest.mark.asyncio
async def test_session_request_plan_review_resolves_and_times_out(tmp_path: Path):
    """The real Session gate resumes on resolve and denies on timeout."""
    from agent.session import Session

    session = Session(Config(cwd=tmp_path))
    payloads: list[dict] = []

    async def callback(payload: dict) -> None:
        payloads.append(payload)

    session.plan_review_callback = callback

    async def approve_soon():
        await asyncio.sleep(0.05)
        req_id = payloads[0]["request_id"]
        assert session.resolve_plan_review(req_id, action="plan_approved", approved=True)

    task = asyncio.create_task(approve_soon())
    result = await session.request_plan_review(summary="Do it")
    await task
    assert result["approved"] is True
    assert payloads[0]["summary"] == "Do it"

    session.config.interaction_timeout = 0.05
    timed_out = await session.request_plan_review(summary="nobody answers")
    assert timed_out["approved"] is False
    assert timed_out["action"] == "plan_timeout"


@pytest.mark.asyncio
async def test_session_artifact_tracking_sets_active_task(tmp_path: Path):
    from agent.session import Session

    session = Session(Config(cwd=tmp_path))
    session.record_artifact(
        {"artifact_type": "task", "active_task_id": "task-1", "active_task_label": "One"}
    )
    assert session.active_task_id == "task-1"
    assert session.get_artifact("task")["active_task_label"] == "One"

    session.record_artifact({"artifact_type": "task", "active_task_id": None})
    assert session.active_task_id is None


# ---------------------------------------------------------------------------
# Plan-gate cancellation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cancel_pending_plan_reviews_resolves_future(tmp_path: Path):
    from agent.session import Session

    session = Session(Config(cwd=tmp_path))
    payloads: list[dict] = []

    async def callback(payload: dict) -> None:
        payloads.append(payload)

    session.plan_review_callback = callback

    async def cancel_soon():
        await asyncio.sleep(0.05)
        assert session.cancel_pending_plan_reviews("User interrupted.") == 1

    task = asyncio.create_task(cancel_soon())
    cancelled = False
    try:
        await session.request_plan_review(summary="Needs approval")
    except (asyncio.CancelledError, Exception):
        cancelled = True
    await task
    assert cancelled or session.pending_plan_reviews == {}
    assert session.pending_plan_reviews == {}


@pytest.mark.asyncio
async def test_update_artifact_accepts_markdown_content_alias(tmp_path: Path):
    config = Config(cwd=tmp_path)
    tool = UpdateArtifactTool(config)
    tool.set_session_hooks(lambda: "sess-alias", None)

    result = await tool.execute(
        ToolInvocation(
            params={
                "artifact_type": "task",
                "markdown_content": "- [x] Step 1\n- [/] Step 2\n- [ ] Step 3\n",
                "title": "Checklist",
            },
            cwd=tmp_path,
        )
    )
    assert result.success is True
    assert result.metadata["done_count"] == 1
    assert result.metadata["total_count"] == 3
    assert result.metadata["active_task_label"] == "Step 2"


def test_humanize_tool_activity_metadata(tmp_path: Path):
    from agent.agent import humanize_tool_activity

    doc_path = tmp_path / "docs" / "DEVELOPMENT_STATUS.md"
    read_meta = humanize_tool_activity(
        "read",
        {"path": str(doc_path), "offset": 1, "limit": 202},
        phase="complete",
        result={"output": "ok", "duration_ms": 120},
        cwd=tmp_path,
    )
    assert read_meta["actionVerb"] == "Analyzed"
    assert read_meta["filePath"] == "docs/DEVELOPMENT_STATUS.md"
    assert read_meta["fileExt"] == "md"
    assert read_meta["lineRange"] == "#L1-202"

    edit_meta = humanize_tool_activity(
        "edit_file",
        {"path": str(tmp_path / "src" / "agent.py")},
        cwd=tmp_path,
    )
    assert edit_meta["actionVerb"] == "Updated"
    assert "agent.py" in edit_meta["label"]

    bash_meta = humanize_tool_activity(
        "bash",
        {"command": "python -m pytest -q"},
        phase="complete",
        result={"output": "18 passed", "exit_code": 0, "duration_ms": 450},
        cwd=tmp_path,
    )
    assert "pytest" in bash_meta["label"].lower()
    assert bash_meta["details"]["exit_code"] == 0
    assert bash_meta["details"]["stdout"] == "18 passed"

    stop_meta = humanize_tool_activity("terminal_stop", {"id": "p1"}, cwd=tmp_path)
    assert stop_meta["label"] == "Terminated background process"


def test_thought_tag_stream_parser():
    from agent.agent import _ThoughtTagStreamParser

    parser = _ThoughtTagStreamParser()
    thoughts: list[str] = []
    visible: list[str] = []

    for chunk in ["<tho", "ught>Inspect", " files</thou", "ght>Done inspecting."]:
        for kind, text in parser.feed(chunk):
            if kind == "thought":
                thoughts.append(text)
            else:
                visible.append(text)
    for kind, text in parser.flush():
        if kind == "thought":
            thoughts.append(text)
        else:
            visible.append(text)

    assert "".join(thoughts) == "Inspect files"
    assert "".join(visible) == "Done inspecting."


@pytest.mark.asyncio
async def test_service_emits_cycles_milestones_and_file_summary(tmp_path: Path):
    from kryth.bridge.service import KrythService
    from kryth.bridge.protocol import CommandRequest
    from tools.base import ToolResult

    emitted: list[tuple[str, dict]] = []

    async def sink(event):
        emitted.append((event.type, event.data))

    service = KrythService(Config(cwd=tmp_path), emit=sink)

    # Set Turbo mode via set_mode command handler
    await service.handle_command(CommandRequest(type="set_mode", payload={"mode": "turbo"}, id="m1"))
    assert service.config.execution_mode == ExecutionMode.AUTO

    # Cycle 1: edit a.py twice + milestone -> must merge into 1 file entry with cumulative lines
    await service._forward_agent_event(
        AgentEvent(
            AgentEventType.TOOL_CALL_START,
            {"call_id": "c1", "name": "edit", "arguments": {"path": "a.py"}, "task_id": "default"},
        )
    )
    await service._forward_agent_event(
        AgentEvent(
            AgentEventType.TOOL_CALL_COMPLETE,
            {
                "call_id": "c1",
                "name": "edit",
                "success": True,
                "output": "ok",
                "task_id": "default",
                "original_content": "a = 1\n",
                "modified_content": "a = 2\n",
                "diff": "--- a.py\n+++ a.py\n@@ -1 +1 @@\n-a = 1\n+a = 2\n",
                "metadata": {"path": "a.py"},
            },
        )
    )
    await service._forward_agent_event(
        AgentEvent(
            AgentEventType.TOOL_CALL_START,
            {"call_id": "c1b", "name": "edit", "arguments": {"path": "a.py"}, "task_id": "default"},
        )
    )
    await service._forward_agent_event(
        AgentEvent(
            AgentEventType.TOOL_CALL_COMPLETE,
            {
                "call_id": "c1b",
                "name": "edit",
                "success": True,
                "output": "ok",
                "task_id": "default",
                "original_content": "a = 2\n",
                "modified_content": "a = 2\nb = 3\n",
                "diff": "--- a.py\n+++ a.py\n@@ -1 +1,2 @@\n a = 2\n+b = 3\n",
                "metadata": {"path": "a.py"},
            },
        )
    )
    await service._forward_agent_event(
        AgentEvent.milestone_text("Updated `a.py` configuration.", task_id="default")
    )

    # Cycle 2: pytest verification -> must allocate cycle-2
    await service._forward_agent_event(
        AgentEvent.tool_call_start("c2", "bash", {"command": "pytest -q"})
    )
    await service._forward_agent_event(
        AgentEvent.tool_call_complete(
            "c2",
            "bash",
            ToolResult.success_result("5 passed", metadata={"command": "pytest -q", "exit_code": 0}),
        )
    )
    await service._forward_agent_event(AgentEvent.agent_error("boom", details={"code": "E1"}))

    starts = [d for t, d in emitted if t == "cycle_activity" and d.get("phase") == "start"]
    assert [s["cycle_id"] for s in starts] == ["cycle-1", "cycle-1", "cycle-2"]

    milestones = [d for t, d in emitted if t == "milestone_text"]
    assert len(milestones) == 1 and "a.py" in milestones[0]["content"]

    summaries = [d for t, d in emitted if t == "file_changes_summary"]
    assert summaries and summaries[-1]["totalFiles"] == 1
    assert summaries[-1]["additions"] == 2 and summaries[-1]["deletions"] == 1

    errors = [d for t, d in emitted if t == "agent_error"]
    assert errors and errors[-1]["error_id"]


@pytest.mark.asyncio
async def test_directory_formatting_and_text_complete_final_fallback(tmp_path: Path):
    from agent.agent import humanize_tool_activity
    from kryth.bridge.service import KrythService

    root_meta = humanize_tool_activity("list_directories", {"path": "."}, cwd=tmp_path)
    assert root_meta["label"] == "Listed workspace directory"
    assert root_meta["filePath"] is None

    sub_meta = humanize_tool_activity("list_dir", {"path": "bbq"}, cwd=tmp_path)
    assert sub_meta["label"] == "Listed bbq/"
    assert sub_meta["filePath"] is None

    emitted: list[tuple[str, dict]] = []

    async def sink(event):
        emitted.append((event.type, event.data))

    service = KrythService(Config(cwd=tmp_path), emit=sink)
    await service._forward_agent_event(AgentEvent.text_delta("Hi there!"))
    await service._forward_agent_event(AgentEvent.text_complete("Hi there!"))
    await service._forward_agent_event(AgentEvent.agent_end(None))

    finals = [d for t, d in emitted if t == "assistant_final"]
    assert finals and finals[-1]["content"] == "Hi there!"
    ends = [d for t, d in emitted if t == "agent_end"]
    assert ends and ends[-1]["response"] == "Hi there!"


@pytest.mark.asyncio
async def test_terminal_read_tools_non_mutating_and_turbo_sets_auto_approval(tmp_path: Path):
    from config.config import ApprovalPolicy, ExecutionMode
    from kryth.bridge.service import KrythService
    from tools.core.terminal import (
        TerminalListTool,
        TerminalLogsTool,
        TerminalStartTool,
        TerminalStatusTool,
    )

    cfg = Config(cwd=tmp_path, approval=ApprovalPolicy.ON_REQUEST, execution_mode=ExecutionMode.PLAN)
    assert TerminalListTool(cfg).is_mutating({}) is False
    assert TerminalStatusTool(cfg).is_mutating({}) is False
    assert TerminalLogsTool(cfg).is_mutating({}) is False
    assert TerminalStartTool(cfg).is_mutating({}) is True

    emitted: list[tuple[str, dict]] = []

    async def sink(event):
        emitted.append((event.type, event.data))

    service = KrythService(cfg, emit=sink)
    await service._handle_set_mode({"mode": "turbo"}, "req-turbo")
    assert service.config.execution_mode == ExecutionMode.AUTO
    assert service.config.approval == ApprovalPolicy.AUTO
    policy_events = [d for t, d in emitted if t == "approval_policy_changed"]
    assert policy_events and policy_events[-1]["approval_policy"] == "auto"

    await service._handle_set_mode({"mode": "planning"}, "req-plan")
    assert service.config.execution_mode == ExecutionMode.PLAN
    assert service.config.approval == ApprovalPolicy.ON_REQUEST
    policy_events = [d for t, d in emitted if t == "approval_policy_changed"]
    assert policy_events[-1]["approval_policy"] == "on_request"


@pytest.mark.asyncio
async def test_preamble_filter_cycle_phase_rotation_and_skipped_write(tmp_path: Path):
    from agent.agent import humanize_tool_activity, is_trivial_tool_preamble
    from kryth.bridge.service import KrythService
    from tools.base import ToolResult

    assert is_trivial_tool_preamble("package.json already exists — using edit instead:") is True
    assert is_trivial_tool_preamble("Now creating the _index.scss files:") is True
    assert is_trivial_tool_preamble("Here's the todo plan:\n1. Add script") is True
    assert is_trivial_tool_preamble("Updated `style.scss` and verified build.") is False

    skipped = humanize_tool_activity(
        "write",
        {"path": "style.scss"},
        phase="complete",
        result={"error": "File already exists", "metadata": {"overwrite_required": True}},
        cwd=tmp_path,
    )
    assert skipped["actionVerb"] == "Skipped"
    assert skipped["label"] == "Skipped existing style.scss"

    emitted: list[tuple[str, dict]] = []

    async def sink(event):
        emitted.append((event.type, event.data))

    service = KrythService(Config(cwd=tmp_path), emit=sink)
    await service._forward_agent_event(AgentEvent.tool_call_start("w1", "write", {"path": "a.scss"}))
    # Trivial preamble must not emit milestone_text or split work tools into a new cycle
    await service._forward_agent_event(AgentEvent.milestone_text("Now updating style.scss:"))
    await service._forward_agent_event(AgentEvent.tool_call_start("e1", "edit", {"path": "b.scss"}))
    # Transitioning from work -> verify (bash) rotates cleanly to cycle-2
    await service._forward_agent_event(AgentEvent.tool_call_start("b1", "bash", {"command": "npm run build"}))
    await service._forward_agent_event(
        AgentEvent.tool_call_complete("b1", "bash", ToolResult.success_result("ok", metadata={"exit_code": 0}))
    )

    starts = [d for t, d in emitted if t == "cycle_activity" and d.get("phase") == "start"]
    assert [s["cycle_id"] for s in starts] == ["cycle-1", "cycle-1", "cycle-2"]
    assert not any(t == "milestone_text" for t, _ in emitted)


def test_gui_launch_aligns_auto_mode_with_auto_approval(monkeypatch, tmp_path: Path):
    from config.config import ApprovalPolicy, ExecutionMode
    import kryth.bridge.server as server_mod

    captured_cfg = {}

    class DummyServer:
        service_epoch = "e1"

        def __init__(self, config, **kwargs):
            captured_cfg["config"] = config

        async def start(self):
            return 0

        async def serve_forever(self):
            return None

    monkeypatch.setattr(server_mod, "WebSocketBridgeServer", DummyServer)
    monkeypatch.setattr(
        server_mod,
        "load_config",
        lambda cwd=None: Config(
            cwd=cwd or tmp_path,
            execution_mode=ExecutionMode.AUTO,
            approval=ApprovalPolicy.ON_REQUEST,
        ),
    )

    server_mod.run_bridge_cli(cwd=tmp_path, ws=True, gui_launch=True, data_root=tmp_path)
    assert captured_cfg["config"].execution_mode == ExecutionMode.AUTO


# ---------------------------------------------------------------------------
# Planning gate unlock (regression: Proceed must authorize implementation)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_proceed_unlocks_workspace_mutations(tmp_path: Path):
    """Regression: `plan_approved` was never set, so Planning could never write.

    In the reported failure the agent planned, the user clicked Proceed, and
    every subsequent `write` was still rejected -> the turn died on a circuit
    breaker. Approval must reach the ApprovalManager.
    """
    from config.config import ApprovalPolicy
    from agent.session import Session
    from safety.approval import ApprovalContext, ApprovalDecision

    config = Config(
        cwd=tmp_path,
        execution_mode=ExecutionMode.PLAN,
        approval=ApprovalPolicy.AUTO,
    )
    session = Session(config)
    target = tmp_path / "style.css"
    context = ApprovalContext(
        tool_name="write",
        params={"path": str(target), "content": "body { color: red }"},
        is_mutating=True,
        affected_paths=[target],
    )

    # Planning mode is read-only until the plan is approved.
    assert await session.approval_manager.check_approval(context) is ApprovalDecision.REJECTED

    payloads: list[dict] = []

    async def callback(payload: dict) -> None:
        payloads.append(payload)

    session.plan_review_callback = callback

    async def approve_soon() -> None:
        await asyncio.sleep(0.05)
        assert session.resolve_plan_review(
            payloads[0]["request_id"], action="plan_approved", approved=True
        )

    task = asyncio.create_task(approve_soon())
    result = await session.request_plan_review(summary="Upgrade the design system")
    await task

    assert result["approved"] is True
    assert session.approval_manager.plan_approved is True
    assert await session.approval_manager.check_approval(context) is ApprovalDecision.APPROVED


@pytest.mark.asyncio
async def test_rejected_plan_keeps_planning_read_only(tmp_path: Path):
    from config.config import ApprovalPolicy
    from agent.session import Session
    from safety.approval import ApprovalContext, ApprovalDecision

    config = Config(cwd=tmp_path, execution_mode=ExecutionMode.PLAN, approval=ApprovalPolicy.AUTO)
    session = Session(config)
    target = tmp_path / "style.css"
    context = ApprovalContext(
        tool_name="write",
        params={"path": str(target), "content": "x"},
        is_mutating=True,
        affected_paths=[target],
    )

    payloads: list[dict] = []

    async def callback(payload: dict) -> None:
        payloads.append(payload)

    session.plan_review_callback = callback

    async def reject_soon() -> None:
        await asyncio.sleep(0.05)
        session.resolve_plan_review(payloads[0]["request_id"], action="plan_rejected", approved=False)

    task = asyncio.create_task(reject_soon())
    result = await session.request_plan_review(summary="Plan")
    await task

    assert result["approved"] is False
    assert session.approval_manager.plan_approved is False
    assert await session.approval_manager.check_approval(context) is ApprovalDecision.REJECTED


def test_reentering_planning_mode_relocks_the_gate(tmp_path: Path):
    """A Proceed for an earlier task must not authorize a later one."""
    from config.config import ApprovalPolicy
    from safety.approval import ApprovalManager

    manager = ApprovalManager(
        ApprovalPolicy.AUTO, tmp_path, execution_mode=ExecutionMode.AUTO
    )
    manager.approve_plan()
    manager.set_execution_mode(ExecutionMode.PLAN)
    assert manager.plan_approved is False


def test_plan_denial_message_names_the_gate_and_the_unlock(tmp_path: Path):
    from config.config import ApprovalPolicy
    from safety.approval import ApprovalContext, ApprovalManager

    manager = ApprovalManager(
        ApprovalPolicy.AUTO, tmp_path, execution_mode=ExecutionMode.PLAN
    )
    context = ApprovalContext(
        tool_name="write",
        params={},
        is_mutating=True,
        affected_paths=[tmp_path / "style.css"],
    )
    message = manager.describe_rejection(context)
    assert "Planning mode" in message
    assert "request_plan_review" in message
    assert "Proceed" in message
    # Non-planning denials keep the generic wording.
    manager.set_execution_mode(ExecutionMode.AUTO)
    assert manager.describe_rejection(context) == "Operation rejected by the approval policy"


@pytest.mark.asyncio
async def test_registry_surfaces_the_planning_gate_to_the_model(tmp_path: Path):
    """The model must be told *why*, or it retries the write with another tool."""
    from config.config import ApprovalPolicy
    from hooks.hook_system import HookSystem
    from safety.approval import ApprovalManager
    from tools.core.write import WriteFileTool
    from tools.registry import ToolRegistry

    config = Config(cwd=tmp_path)
    registry = ToolRegistry(config)
    registry.register(WriteFileTool(config))
    hooks = HookSystem(config)
    manager = ApprovalManager(
        ApprovalPolicy.AUTO, tmp_path, execution_mode=ExecutionMode.PLAN
    )

    result = await registry.invoke(
        "write",
        {"path": "style.css", "content": "body {}"},
        cwd=tmp_path,
        hook_system=hooks,
        approval_manager=manager,
    )

    assert result.success is False
    assert "request_plan_review" in (result.error or "")
    assert result.metadata["planning_blocked"] is True
    assert result.metadata["denied"] is True
    assert not (tmp_path / "style.css").exists()


def test_repeated_policy_denial_stops_without_rollback():
    from context.loop_detector import LoopDetector

    detector = LoopDetector()
    denial = "Blocked by Planning mode: write changes the workspace"
    for _ in range(3):
        detector.record_outcome(False, denial, retryable=False)

    status = detector.inspect()
    assert status.level == "circuit_breaker"
    assert status.reason == "policy_block"
    assert "No workspace changes were rolled back" in status.message


def test_repeated_retryable_error_still_trips_the_breaker():
    from context.loop_detector import LoopDetector

    detector = LoopDetector()
    for _ in range(3):
        detector.record_outcome(False, "Connection reset by peer")

    status = detector.inspect()
    assert status.level == "circuit_breaker"
    assert status.reason == "repeated_error"


@pytest.mark.asyncio
async def test_yolo_does_not_bypass_the_workspace_boundary(tmp_path: Path):
    """Audit V6: YOLO approved out-of-workspace writes before the boundary check."""
    from config.config import ApprovalPolicy
    from safety.approval import ApprovalContext, ApprovalDecision, ApprovalManager

    manager = ApprovalManager(ApprovalPolicy.YOLO, tmp_path)
    outside = tmp_path.parent / "outside-workspace.txt"
    inside = tmp_path / "inside-workspace.txt"

    def context(path: Path) -> ApprovalContext:
        return ApprovalContext(
            tool_name="write",
            params={"path": str(path)},
            is_mutating=True,
            affected_paths=[path],
            crosses_workspace_boundary=not str(path).startswith(str(tmp_path)),
        )

    assert (
        await manager.check_approval(context(outside))
        is ApprovalDecision.NEEDS_CONFIRMATION
    )
    assert await manager.check_approval(context(inside)) is ApprovalDecision.APPROVED
