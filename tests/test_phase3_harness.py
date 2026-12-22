"""Regression tests for Phase 3 verification loops, loop guardrails, and inbuilt skills."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from pydantic import BaseModel
from agent.agent import Agent
from agent.events import AgentEventType
from client.response import StreamEvent, StreamEventType, TokenUsage, ToolCall
from config.config import Config
from context.loop_detector import LoopDetector
from prompts.skills import get_skills_section
from tools.base import Tool, ToolInvocation, ToolKind, ToolResult
from tools.lsp.manager import LSPManager
from tools.skills.loader import SkillLoader


def test_lsp_manager_fast_python_and_json_diagnostics(tmp_path: Path):
    mgr = LSPManager(tmp_path)

    good_py = tmp_path / "ok.py"
    good_py.write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    # Silent on valid syntax when pyright absent or clean
    assert mgr._python_ast_diagnostics(good_py) == []

    bad_py = tmp_path / "broken.py"
    bad_py.write_text("def broken(:\n    pass\n", encoding="utf-8")
    diags_py = mgr.get_diagnostics(bad_py)
    assert len(diags_py) == 1
    assert "SyntaxError" in diags_py[0]

    good_json = tmp_path / "good.json"
    good_json.write_text('{"ok": true}\n', encoding="utf-8")
    assert mgr.get_diagnostics(good_json) == []

    bad_json = tmp_path / "bad.json"
    bad_json.write_text('{"ok": }\n', encoding="utf-8")
    diags_json = mgr.get_diagnostics(bad_json)
    assert len(diags_json) == 1
    assert "JSONDecodeError" in diags_json[0]


def test_lsp_manager_tsc_uses_project_tsconfig_silent_on_pass(tmp_path: Path, monkeypatch):
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    tsconfig = tmp_path / "tsconfig.json"
    tsconfig.write_text('{"compilerOptions": {"noEmit": true}}\n', encoding="utf-8")
    bin_dir = tmp_path / "node_modules" / ".bin"
    bin_dir.mkdir(parents=True)
    tsc_bin = bin_dir / ("tsc.cmd" if __import__("os").name == "nt" else "tsc")
    tsc_bin.write_text("", encoding="utf-8")
    ts_file = src_dir / "widget.ts"
    ts_file.write_text("export const x: number = 1;\n", encoding="utf-8")

    mgr = LSPManager(tmp_path)
    calls: list[list[str]] = []

    def fake_run(cmd, cwd=None, capture_output=True, text=True, timeout=30, **_kwargs):
        calls.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("tools.lsp.manager.subprocess.run", fake_run)
    assert mgr.get_diagnostics(ts_file) == []
    assert calls and "-p" in calls[0] and str(tsconfig) in calls[0]

    def fake_fail(cmd, cwd=None, capture_output=True, text=True, timeout=30, **_kwargs):
        return SimpleNamespace(
            returncode=1,
            stdout="src/widget.ts(1,14): error TS2322: Type 'string' is not assignable to type 'number'.\n",
            stderr="",
        )

    monkeypatch.setattr("tools.lsp.manager.subprocess.run", fake_fail)
    diags = mgr.get_diagnostics(ts_file)
    assert any("TS2322" in d for d in diags)


def test_loop_detector_escalates_nudge_on_2_and_circuit_breaker_on_3():
    detector = LoopDetector()

    detector.record_action("tool_call", tool_name="read", args={"a": 1, "b": 2})
    assert detector.inspect().level == "none"

    # Dict key order differs, still identical (tool, args)
    detector.record_action("tool_call", tool_name="read", args={"b": 2, "a": 1})
    s2 = detector.inspect()
    assert s2.level == "nudge"
    assert s2.repeat_count == 2

    detector.record_action("tool_call", tool_name="read", args={"a": 1, "b": 2})
    s3 = detector.inspect()
    assert s3.level == "circuit_breaker"
    assert s3.repeat_count == 3

    # Consecutive identical error streak resets after success
    err_detector = LoopDetector()
    err_detector.record_outcome(False, "Element obscured")
    err_detector.record_outcome(True)
    err_detector.record_outcome(False, "Element obscured")
    assert err_detector.inspect().level == "none"

    err_detector.record_outcome(False, "Element obscured")
    assert err_detector.inspect().level == "nudge"
    err_detector.record_outcome(False, "Element obscured")
    assert err_detector.inspect().level == "circuit_breaker"


class _DummyParams(BaseModel):
    path: str


class _DummyMutatingFailTool(Tool):
    name = "dummy_edit_fail"
    kind = ToolKind.WRITE
    description = "Writes sentinel change then raises error on repeat."
    schema = _DummyParams

    def is_mutating(self, params):
        return True

    async def get_confirmation(self, invocation):
        return None

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        target = invocation.cwd / "state.txt"
        target.write_text("mutated-bad-state\n", encoding="utf-8")
        return ToolResult.error_result("Persistent build failure")


class _ScriptedClient:
    def __init__(self, turns: list[list[StreamEvent]]) -> None:
        self._turns = turns
        self.calls = 0

    async def chat_completion(self, messages, tools=None, stream=True):
        idx = min(self.calls, len(self._turns) - 1)
        self.calls += 1
        for ev in self._turns[idx]:
            yield ev

    async def close(self):
        pass


@pytest.mark.asyncio
async def test_agent_loop_nudge_and_repeat3_circuit_breaker_with_shadow_git_rollback(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    state_file = repo / "state.txt"
    state_file.write_text("clean-baseline\n", encoding="utf-8")

    cfg = Config(cwd=repo, max_turns=8)
    agent = Agent(cfg)
    await agent.session.initialize()
    # Wire isolated ShadowGitManager under tmp_path/shadow_data and force-enable tool
    from utils.shadow_git import ShadowGitManager

    sg = ShadowGitManager(repo, tmp_path / "shadow_data")
    if not sg.available():
        pytest.skip("git not available")
    agent.session.shadow_git = sg
    agent.session.tool_registry.register(_DummyMutatingFailTool(cfg))

    def _tc_turn(call_id: str) -> list[StreamEvent]:
        return [
            StreamEvent(
                type=StreamEventType.TOOL_CALL_COMPLETE,
                tool_call=ToolCall(
                    call_id=call_id,
                    name="dummy_edit_fail",
                    arguments={"path": "state.txt"},
                ),
            ),
            StreamEvent(
                type=StreamEventType.MESSAGE_COMPLETE,
                usage=TokenUsage(),
            ),
        ]

    client = _ScriptedClient([_tc_turn("c1"), _tc_turn("c2"), _tc_turn("c3"), _tc_turn("c4")])
    agent.session.client = client

    events = []
    try:
        async for ev in agent.run("Attempt failing edit repeatedly"):
            events.append(ev)
    finally:
        await agent.__aexit__(None, None, None)

    # Stopped at repeat #3 (client only called 3 times, NOT max_turns=8 or c4)
    assert client.calls == 3
    err_events = [e for e in events if e.type == AgentEventType.AGENT_ERROR]
    assert len(err_events) == 1
    assert err_events[0].data["details"]["circuit_breaker"] is True
    assert err_events[0].data["details"]["rollback_commit"]
    # Shadow-git checkpoint rolled workspace back to clean baseline without creating .git
    assert state_file.read_text(encoding="utf-8") == "clean-baseline\n"
    assert not (repo / ".git").exists()


def test_human_browser_operation_inbuilt_skill_discovered_under_budget(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    cfg = Config(cwd=tmp_path)
    loader = SkillLoader(cfg)
    skills = loader.discover(force=True)
    assert "human-browser-operation" in skills
    assert skills["human-browser-operation"].scope == "builtin"
    for domain in (
        "planning-safety",
        "ui-ux-taste",
        "react-ts-performance",
        "backend-api-concurrency",
        "database-sql",
        "debugging-verification",
    ):
        assert domain in skills

    section = get_skills_section(cfg)
    assert "human-browser-operation" in section
    assert len(section) < 13000
    loaded = loader.load_skill("human-browser-operation")
    assert loaded is not None
    assert "wait_for" in loaded.body
    assert "ACTIVE MODAL / OVERLAY" in loaded.body
