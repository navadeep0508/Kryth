"""Fresh-conversation task isolation.

Regression: a fresh chat inherited the previous session's unfinished task.
The stale checkpoint was injected into the system prompt as a "Development
checkpoint" and re-adopted by ``Agent.run`` as a running task, so after
answering "open yputube" the agent kept executing the unrelated
``Demo.tsx`` task instead of stopping.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from agent.agent import Agent
from agent.events import AgentEventType
from agent.session import Session
from client.response import (
    StreamEvent,
    StreamEventType,
    TextDelta,
    TokenUsage,
    ToolCall,
)
from config.config import Config
from utils.development_supervisor import TASK_RUNNING, DevelopmentSupervisor


# A distinctive marker so the assertions cannot be satisfied by unrelated
# content (developer instructions, user memory, project files).
STALE_MARKER = "ZephyrDemoWidget"
STALE_TASK = f"Create {STALE_MARKER} in src/"


def _workspace(tmp_path: Path) -> Path:
    """Make the workspace unambiguous so the agent does not ask for a project."""
    (tmp_path / "package.json").write_text('{"name": "demo"}\n', encoding="utf-8")
    return tmp_path


def _leave_stale_task(tmp_path: Path) -> str:
    """Leave behind an unfinished task from an earlier session."""
    supervisor = DevelopmentSupervisor(tmp_path)
    task_id = supervisor.begin_task(STALE_TASK)
    supervisor.add_task_step("step-1", f"Create {STALE_MARKER}")
    supervisor.state = supervisor._load()
    assert supervisor.state["task_checkpoint"]["status"] == TASK_RUNNING
    assert supervisor.state["task_checkpoint"]["pending_steps"] == [
        f"Create {STALE_MARKER}"
    ]
    return task_id


def _system_prompt(session: Session) -> str:
    messages = session.context_manager.get_messages()
    assert messages and messages[0]["role"] == "system"
    return messages[0]["content"]


@pytest.mark.asyncio
async def test_new_chat_drops_stale_task_from_prompt_and_state(tmp_path: Path):
    """Starting a new chat clears the previous session's task state."""

    _workspace(tmp_path)
    stale_task_id = _leave_stale_task(tmp_path)

    session = Session(Config(cwd=tmp_path))
    await session.initialize()
    try:
        # Before the fix the unfinished task was injected into the prompt.
        assert STALE_MARKER in _system_prompt(session)
        assert session.task_resume_enabled is True

        session.reset()

        # The prompt no longer advertises the stale task.
        assert STALE_MARKER not in _system_prompt(session)
        assert session.task_resume_enabled is False

        # The checkpoint is no longer active, and the plan continuation state
        # that used to drive the "Continue the task..." loop is gone.
        supervisor = DevelopmentSupervisor(tmp_path)
        checkpoint = supervisor.state["task_checkpoint"]
        assert checkpoint["status"] != TASK_RUNNING
        assert checkpoint["pending_steps"] == []
        assert checkpoint["steps"] == []
        assert supervisor.state["current_task"] is None
        assert supervisor.state["benchmark_phases"] == {}

        # The task itself is kept aside so an explicit resume can restore it.
        assert supervisor.state["cleared_task"]["task_id"] == stale_task_id
        assert supervisor.state["cleared_task"]["pending_steps"] == [
            f"Create {STALE_MARKER}"
        ]
    finally:
        await session.mcp_manager.shutdown()


@pytest.mark.asyncio
async def test_fresh_chat_turn_ends_cleanly_on_text_only_response(tmp_path: Path):
    """A fresh chat answers the user's message and stops.

    The stale task used to be re-adopted as a running task, so the turn kept
    looping with "Continue the task... Remaining plan steps: Create Demo.tsx"
    instead of ending on the assistant's final message.
    """

    _workspace(tmp_path)
    stale_task_id = _leave_stale_task(tmp_path)

    agent = Agent(Config(cwd=tmp_path))
    session = agent.session
    await session.initialize()
    try:
        session.reset()

        calls: list[list[dict]] = []

        async def fake_chat_completion(self, messages, tools=None, stream=True):
            calls.append(list(messages))
            yield StreamEvent(
                type=StreamEventType.TEXT_DELTA,
                text_delta=TextDelta(
                    "YouTube is now open. What would you like to do there?"
                ),
            )
            yield StreamEvent(
                type=StreamEventType.MESSAGE_COMPLETE,
                usage=TokenUsage(prompt_tokens=50, completion_tokens=12, total_tokens=62),
            )

        with patch("client.llm_client.LLMClient.chat_completion", fake_chat_completion):
            events = [event async for event in agent.run("open yputube")]

        # One model call: the turn ended on the assistant's final message
        # instead of continuing the previous session's task.
        assert len(calls) == 1, f"Expected a single model call, got {len(calls)}"

        # The model never saw the stale task.
        assert STALE_MARKER not in calls[0][0]["content"]

        # The turn terminated cleanly and reported an end to the caller, which
        # is what puts the UI back into its Ready state.
        assert agent._loop_finished_cleanly is True
        assert events[-1].type is AgentEventType.AGENT_END

        # The turn ran under a new task: no step from the earlier session was
        # carried over, and the stale task id was not reused.
        supervisor = DevelopmentSupervisor(tmp_path)
        checkpoint = supervisor.state["task_checkpoint"]
        assert checkpoint["task_id"] != stale_task_id
        assert checkpoint["pending_steps"] == []
        assert checkpoint["steps"] == []
    finally:
        await session.mcp_manager.shutdown()


@pytest.mark.asyncio
async def test_explicit_resume_reactivates_a_cleared_task(tmp_path: Path):
    """An explicit resume puts the cleared task back within reach."""

    _workspace(tmp_path)
    _leave_stale_task(tmp_path)

    session = Session(Config(cwd=tmp_path))
    await session.initialize()
    try:
        session.reset()
        assert session.task_resume_enabled is False
        assert STALE_MARKER not in _system_prompt(session)

        assert session.enable_task_resume() is True
        assert session.task_resume_enabled is True
        assert STALE_MARKER in _system_prompt(session)

        supervisor = DevelopmentSupervisor(tmp_path)
        assert supervisor.state["task_checkpoint"]["status"] == TASK_RUNNING
    finally:
        await session.mcp_manager.shutdown()


@pytest.mark.asyncio
async def test_fresh_chat_does_not_continue_a_stale_task_after_a_tool_call(
    tmp_path: Path,
):
    """The reported symptom: the agent kept working the old task after answering.

    The model opened a page (a tool call), answered the user, and then the
    continuation loop noticed the stale task's pending steps and asked it to
    "Continue the task... Remaining plan steps: Create ZephyrDemoWidget" — so
    the agent carried on executing the previous session's task and the turn
    never ended, leaving the UI stuck on its running status.
    """

    _workspace(tmp_path)
    stale_task_id = _leave_stale_task(tmp_path)
    (tmp_path / "notes.txt").write_text("hello\n", encoding="utf-8")

    agent = Agent(Config(cwd=tmp_path))
    session = agent.session
    await session.initialize()
    try:
        session.reset()

        calls: list[list[dict]] = []

        async def fake_chat_completion(self, messages, tools=None, stream=True):
            calls.append(list(messages))
            if len(calls) == 1:
                # The model opens the page.
                yield StreamEvent(
                    type=StreamEventType.TOOL_CALL_COMPLETE,
                    tool_call=ToolCall(
                        call_id="call-read-1",
                        name="read",
                        arguments={"path": "notes.txt"},
                    ),
                )
            else:
                # Then it answers the user. A continuation would land here
                # too, which is why the call count is asserted below.
                yield StreamEvent(
                    type=StreamEventType.TEXT_DELTA,
                    text_delta=TextDelta(
                        "YouTube is now open. What would you like to do there?"
                    ),
                )
            yield StreamEvent(
                type=StreamEventType.MESSAGE_COMPLETE,
                usage=TokenUsage(prompt_tokens=50, completion_tokens=12, total_tokens=62),
            )

        with patch("client.llm_client.LLMClient.chat_completion", fake_chat_completion):
            events = [event async for event in agent.run("open yputube")]

        # Two model calls: one to propose the tool call, one to answer after
        # the tool result. A third call would mean the continuation loop picked
        # the previous session's task back up.
        assert len(calls) == 2, f"Expected two model calls, got {len(calls)}"

        # No continuation prompt was sent, and the model never saw the stale
        # task.
        for call in calls:
            sent = "\n".join(str(m.get("content") or "") for m in call)
            assert "Continue the task" not in sent
            assert "Remaining plan steps" not in sent
        assert STALE_MARKER not in calls[0][0]["content"]

        # The turn terminated cleanly and reported an end to the caller, which
        # is what puts the UI back into its Ready state.
        assert agent._loop_finished_cleanly is True
        assert events[-1].type is AgentEventType.AGENT_END

        # The turn ran under a new task: no step from the earlier session was
        # carried over, and the stale task id was not reused.
        supervisor = DevelopmentSupervisor(tmp_path)
        checkpoint = supervisor.state["task_checkpoint"]
        assert checkpoint["task_id"] != stale_task_id
        assert checkpoint["pending_steps"] == []
        assert checkpoint["steps"] == []
    finally:
        await session.mcp_manager.shutdown()


@pytest.mark.asyncio
async def test_unresumed_agent_startup_isolates_stale_benchmark_phases(tmp_path: Path):
    """Fresh Agent(__aenter__ without resume) must not inherit old benchmark phases."""

    _workspace(tmp_path)
    supervisor = DevelopmentSupervisor(tmp_path)
    supervisor.begin_task(STALE_TASK)
    supervisor.add_benchmark_phase("phase.1", f"Implement {STALE_MARKER}")

    calls: list[list[dict]] = []

    async def fake_chat_completion(self, messages, tools=None, stream=True):
        calls.append(list(messages))
        if len(calls) == 1:
            yield StreamEvent(
                type=StreamEventType.TOOL_CALL_COMPLETE,
                tool_call=ToolCall(
                    call_id="call-br-1",
                    name="browser",
                    arguments={"action": "navigate", "url": "https://www.youtube.com/"},
                ),
            )
        else:
            yield StreamEvent(
                type=StreamEventType.TEXT_DELTA,
                text_delta=TextDelta("YouTube is now open."),
            )
        yield StreamEvent(
            type=StreamEventType.MESSAGE_COMPLETE,
            usage=TokenUsage(prompt_tokens=40, completion_tokens=10, total_tokens=50),
        )

    with patch("client.llm_client.LLMClient.chat_completion", fake_chat_completion):
        async with Agent(Config(cwd=tmp_path)) as agent:
            assert agent.session.task_resume_enabled is False
            events = [event async for event in agent.run("open youtube")]

    assert len(calls) == 2
    assert STALE_MARKER not in calls[0][0]["content"]
    assert agent._loop_finished_cleanly is True
    assert events[-1].type is AgentEventType.AGENT_END
    reloaded = DevelopmentSupervisor(tmp_path)
    assert reloaded.state["benchmark_phases"] == {}


@pytest.mark.asyncio
async def test_fresh_turn_does_not_reuse_stale_execution_record(tmp_path: Path):
    """Un-resumed Agent.run('open youtube') must not adopt an old in-progress execution record."""
    import json
    from utils.execution_record import ExecutionRecorder

    _workspace(tmp_path)
    old_recorder = ExecutionRecorder(tmp_path)
    old_id = old_recorder.start("open youtube", plan=["[d8cd2524] Add demo route to App.tsx (pending)"])

    async def fake_chat_completion(self, messages, tools=None, stream=True):
        yield StreamEvent(
            type=StreamEventType.TEXT_DELTA,
            text_delta=TextDelta("Opened YouTube."),
        )
        yield StreamEvent(
            type=StreamEventType.MESSAGE_COMPLETE,
            usage=TokenUsage(prompt_tokens=20, completion_tokens=5, total_tokens=25),
        )

    with patch("client.llm_client.LLMClient.chat_completion", fake_chat_completion):
        async with Agent(Config(cwd=tmp_path)) as agent:
            events = [ev async for ev in agent.run("open youtube")]

    end_ev = events[-1]
    assert end_ev.type is AgentEventType.AGENT_END
    new_record_path = Path(end_ev.data["execution_record"])
    assert new_record_path.stem != old_id
    stored = json.loads(new_record_path.read_text(encoding="utf-8"))
    assert stored["plan"] == []


@pytest.mark.asyncio
async def test_begin_task_force_clears_stale_benchmark_phases(tmp_path: Path):
    """begin_task(..., force=True) must clear benchmark_phases from any prior task."""

    supervisor = DevelopmentSupervisor(tmp_path)
    supervisor.begin_task("old task")
    supervisor.add_benchmark_phase("benchmark.phase.01", "Old incomplete phase")
    assert supervisor.has_incomplete_benchmark_phases() is True

    supervisor.begin_task("open youtube", force=True)
    reloaded = DevelopmentSupervisor(tmp_path)
    assert reloaded.state["benchmark_phases"] == {}
    assert reloaded.all_benchmark_phases_verified() is True


@pytest.mark.asyncio
async def test_agent_run_does_not_inject_empty_continuation_on_error_or_unclean_stop(tmp_path: Path):
    """No blind 'Continue the task from the current state.' fallback when remaining work is empty."""
    from unittest.mock import MagicMock
    from agent.events import AgentEvent

    _workspace(tmp_path)
    agent = Agent(Config(cwd=tmp_path))
    agent.session.context_manager = MagicMock()
    agent.session.development_supervisor.begin_task("open youtube", force=True)

    calls = 0

    async def fake_loop_with_error():
        nonlocal calls
        calls += 1
        agent._loop_finished_cleanly = False
        yield AgentEvent.tool_call_start("c1", "browser", {"action": "navigate", "url": "https://www.youtube.com/"})
        yield AgentEvent.agent_error("Provider error after tool")

    agent._agentic_loop = fake_loop_with_error
    events = [ev async for ev in agent.run("open youtube")]
    assert calls == 1
    assert events[-1].type is AgentEventType.AGENT_END

    # Even without AGENT_ERROR, an unclean stop with empty pending_steps/phases must not continue.
    agent2 = Agent(Config(cwd=tmp_path))
    agent2.session.context_manager = MagicMock()
    calls2 = 0

    async def fake_loop_unclean_no_work():
        nonlocal calls2
        calls2 += 1
        agent2._loop_finished_cleanly = False
        yield AgentEvent.tool_call_start("c2", "browser", {"action": "navigate", "url": "https://www.youtube.com/"})

    agent2._agentic_loop = fake_loop_unclean_no_work
    events2 = [ev async for ev in agent2.run("open youtube")]
    assert calls2 == 1
    assert events2[-1].type is AgentEventType.AGENT_END
