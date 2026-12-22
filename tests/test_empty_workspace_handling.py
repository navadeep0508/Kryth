"""Regression tests for empty/new workspace handling in Agent and KrythService."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from agent.agent import Agent
from agent.events import AgentEventType
from client.response import StreamEvent, StreamEventType, TextDelta, TokenUsage
from config.config import Config
from context.workspace import validate_workspace
from kryth.bridge.protocol import BridgeEvent, CommandRequest
from kryth.bridge.service import KrythService, is_system_workspace_root


def _fake_text_completion(reply: str):
    async def _chat_completion(self, messages, tools=None, stream=True):
        del self, messages, tools, stream
        yield StreamEvent(type=StreamEventType.TEXT_DELTA, text_delta=TextDelta(content=reply))
        yield StreamEvent(
            type=StreamEventType.MESSAGE_COMPLETE,
            usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        )

    return _chat_completion


def test_validate_workspace_ignores_internal_kryth_directory(tmp_path: Path) -> None:
    """Internal `.kryth` metadata should not disguise an empty workspace."""
    kryth_dir = tmp_path / ".kryth"
    kryth_dir.mkdir()
    (kryth_dir / "development_checkpoint.json").write_text("{}", encoding="utf-8")

    info = validate_workspace(tmp_path)
    assert info.is_empty is True
    assert info.is_new_workspace is True
    assert info.is_ambiguous is True


@pytest.mark.asyncio
async def test_ambiguous_workspace_error_does_not_duplicate_question(tmp_path: Path) -> None:
    """When hint already includes the clarifying question, it must not repeat twice."""
    agent = Agent(Config(cwd=tmp_path))
    await agent.session.initialize()
    try:
        events = [event async for event in agent.run("test message")]
        assert len(events) == 1
        assert events[0].type == AgentEventType.AGENT_ERROR
        error_text = events[0].data["error"]
        question = "Did you mean to start a new project here, or point KRYTH at a different directory?"
        assert error_text.count(question) == 1
        assert events[0].data["details"]["ambiguous_workspace"] is True
        assert agent.session.turns == 0
    finally:
        await agent.__aexit__(None, None, None)


@pytest.mark.asyncio
async def test_creation_intent_authorizes_blank_workspace_for_session(tmp_path: Path) -> None:
    """Explicit build/create prompts authorize the blank workspace and persist across turns."""
    agent = Agent(Config(cwd=tmp_path))
    await agent.session.initialize()
    try:
        with patch(
            "client.llm_client.LLMClient.chat_completion",
            _fake_text_completion("Created project scaffold."),
        ):
            events_1 = [event async for event in agent.run("Build a python CLI app")]
            assert events_1[0].type == AgentEventType.AGENT_START
            assert events_1[-1].type == AgentEventType.AGENT_END
            assert agent.session.workspace_confirmed is True

            events_2 = [event async for event in agent.run("What should we do next?")]
            assert events_2[0].type == AgentEventType.AGENT_START
            assert events_2[-1].type == AgentEventType.AGENT_END
    finally:
        await agent.__aexit__(None, None, None)


@pytest.mark.asyncio
async def test_interactive_user_input_resolves_ambiguous_workspace_and_runs_prompt(
    tmp_path: Path,
) -> None:
    """With user_input_callback attached, ambiguous workspaces ask interactively and resume."""
    asked: list[dict] = []

    async def on_user_input(payload: dict) -> None:
        asked.append(payload)

    agent = Agent(Config(cwd=tmp_path), user_input_callback=on_user_input)
    await agent.session.initialize()
    try:
        async def resolve_soon() -> None:
            for _ in range(100):
                if asked:
                    agent.session.resolve_user_input(
                        asked[0]["request_id"],
                        "Start a new project here",
                        skipped=False,
                    )
                    return
                await asyncio.sleep(0.01)
            raise AssertionError("Expected workspace clarification prompt")

        with patch(
            "client.llm_client.LLMClient.chat_completion",
            _fake_text_completion("Started in blank workspace."),
        ):
            resolver = asyncio.create_task(resolve_soon())
            events = [event async for event in agent.run("test message")]
            await resolver

        assert len(asked) == 1
        assert asked[0]["source"] == "workspace_check"
        assert events[0].type == AgentEventType.AGENT_START
        assert events[0].data["message"] == "test message"
        assert events[-1].type == AgentEventType.AGENT_END
        assert agent.session.workspace_confirmed is True
    finally:
        await agent.__aexit__(None, None, None)


@pytest.mark.asyncio
async def test_kryth_service_allows_prompts_in_empty_workspace_and_after_cwd_switch(
    tmp_path: Path,
) -> None:
    """Desktop KrythService runs prompts directly in newly opened empty directories."""
    ws1 = tmp_path / "empty_one"
    ws2 = tmp_path / "empty_two"
    ws1.mkdir()
    ws2.mkdir()
    events: list[BridgeEvent] = []

    async def emit(ev: BridgeEvent) -> None:
        events.append(ev)

    svc = KrythService(Config(cwd=ws1), emit=emit)
    with patch(
        "client.llm_client.LLMClient.chat_completion",
        _fake_text_completion("Ready to build here."),
    ):
        await svc.start()
        try:
            await svc.handle_command(
                CommandRequest(type="submit_prompt", id="p1", payload={"message": "hello"})
            )
            assert svc._turn_task is not None
            await asyncio.wait_for(svc._turn_task, timeout=5.0)
            assert not any(ev.type == "agent_error" for ev in events)
            assert any(ev.type == "agent_end" for ev in events)

            events.clear()
            await svc.handle_command(
                CommandRequest(type="set_cwd", id="c1", payload={"cwd": str(ws2)})
            )
            await svc.handle_command(
                CommandRequest(type="submit_prompt", id="p2", payload={"message": "solve"})
            )
            assert svc._turn_task is not None
            await asyncio.wait_for(svc._turn_task, timeout=5.0)
            assert not any(ev.type == "agent_error" for ev in events)
            assert any(ev.type == "agent_end" for ev in events)
        finally:
            await svc.close()


def _system_root() -> Path:
    """An existing directory on this platform that is never a valid project root."""
    if os.name == "nt":
        return Path(os.environ.get("SystemRoot") or r"C:\Windows")
    return Path("/etc")


def test_is_system_workspace_root_rejects_only_system_roots(tmp_path: Path) -> None:
    """System roots are rejected; ordinary project folders stay valid."""
    assert is_system_workspace_root(_system_root())
    assert not is_system_workspace_root(tmp_path)
    assert not is_system_workspace_root(tmp_path / "packages" / "app")
    if os.name == "nt":
        assert is_system_workspace_root(Path(os.environ.get("SystemDrive", "C:") + "\\"))


@pytest.mark.asyncio
async def test_set_cwd_rejects_system_directory(tmp_path: Path) -> None:
    """`set_cwd` must refuse system folders instead of opening a broken workspace."""
    events: list[BridgeEvent] = []

    async def emit(ev: BridgeEvent) -> None:
        events.append(ev)

    svc = KrythService(Config(cwd=tmp_path), emit=emit)
    await svc.handle_command(
        CommandRequest(type="set_cwd", id="c1", payload={"cwd": str(_system_root())})
    )

    results = [ev for ev in events if ev.type == "command_result"]
    assert results, "set_cwd must answer with a command_result"
    assert results[0].data["command"] == "set_cwd"
    assert results[0].data["ok"] is False
    assert "system directory" in results[0].data["message"]
