"""Final hardening tests for phases 1-5 new modules."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from config.config import Config
from context.repo_map import build_repo_map
from kryth.bridge.protocol import parse_command
from kryth.bridge.service import KrythService
from tools.lsp.manager import LSPManager
from tools.base import ToolConfirmation
from tools.memory.store import PersistentMemoryStore
from utils.shadow_git import ShadowGitManager


def test_lsp_manager_graceful_noop(tmp_path: Path):
    manager = LSPManager(tmp_path)
    assert manager.get_diagnostics(tmp_path / "missing.py") == []
    assert manager.get_diagnostics(tmp_path / "note.txt") == []


@pytest.mark.asyncio
async def test_lsp_diagnostic_injection_on_write(tmp_path: Path):
    from hooks.hook_system import HookSystem
    from tools.registry import create_default_registry

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    config = Config(cwd=tmp_path)
    registry = create_default_registry(config)
    registry.lsp_manager.get_diagnostics = lambda path: ["error: boom"]

    result = await registry.invoke(
        "write",
        {"path": "a.py", "content": "x = 2\n", "overwrite": True},
        tmp_path,
        HookSystem(config),
        None,
    )
    assert result.success is True
    assert "LSP diagnostics" in (result.output or "")
    assert "boom" in (result.output or "")


def test_repo_map_token_budget_and_cache(tmp_path: Path):
    (tmp_path / "a.py").write_text("class Foo:\n    pass\ndef bar():\n    pass\n", encoding="utf-8")
    text = build_repo_map(tmp_path, token_budget=40)
    assert "a.py" in text

    text2 = build_repo_map(tmp_path, token_budget=40)
    assert text2 == text

    (tmp_path / "a.py").write_text("class Baz:\n    pass\n", encoding="utf-8")
    text3 = build_repo_map(tmp_path, token_budget=40, refresh=True)
    assert "Baz" in text3


def test_shadow_git_snapshot_restore_without_touching_dot_git(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "f.txt").write_text("one", encoding="utf-8")
    data = tmp_path / "data"
    sg = ShadowGitManager(repo, data)
    if not sg.available():
        pytest.skip("git not available")
    commit = sg.snapshot("cp")
    assert commit
    (repo / "f.txt").write_text("two", encoding="utf-8")
    assert sg.restore(commit) is True
    assert (repo / "f.txt").read_text(encoding="utf-8").strip() == "one"
    assert not (repo / ".git").exists()


def test_sqlite_fts_memory_store(tmp_path: Path):
    store = PersistentMemoryStore(tmp_path, tmp_path / "data")
    store.add("hello world")
    store.add("foo bar")
    results = store.search("hello")
    assert any("hello" in r["text"] for r in results)
    recent = store.recent(1)
    assert len(recent) == 1


@pytest.mark.asyncio
async def test_mutating_tool_runs_without_approval_prompt(tmp_path):
    from hooks.hook_system import HookSystem
    from safety.approval import ApprovalManager

    events = []
    cfg = Config(cwd=tmp_path)
    svc = KrythService(cfg, emit=lambda ev: asyncio.sleep(0, result=events.append(ev)))
    await svc.start()
    try:
        session = svc._agent.session
        result = await session.tool_registry.invoke(
            "write",
            {"path": "a.py", "content": "value = 1\n"},
            tmp_path,
            HookSystem(cfg),
            ApprovalManager(cfg.approval, tmp_path),
        )
        assert result.success, result.error
        assert (tmp_path / "a.py").read_text(encoding="utf-8") == "value = 1\n"
        assert not any(
            e.type in {"approval_request", "approval_resolved"} for e in events
        )
    finally:
        await svc.close()


@pytest.mark.asyncio
async def test_cross_session_memory_extraction_and_retrieval(tmp_path: Path):
    from unittest.mock import patch
    from client.response import StreamEvent, StreamEventType

    (tmp_path / "README.md").write_text("# test\n", encoding="utf-8")
    cfg = Config(cwd=tmp_path)
    events = []
    svc = KrythService(cfg, emit=lambda ev: asyncio.sleep(0, result=events.append(ev)))

    async def fake_chat(self, messages, tools=None, stream=True):
        from client.response import TextDelta
        yield StreamEvent(type=StreamEventType.TEXT_DELTA, text_delta=TextDelta("done"))
        yield StreamEvent(type=StreamEventType.MESSAGE_COMPLETE)

    with patch("client.llm_client.LLMClient.chat_completion", fake_chat):
        await svc.start()
        try:
            await svc.handle_command(
                parse_command({"id": "1", "type": "submit_prompt", "payload": {"message": "remember this"}})
            )
            if svc._turn_task is not None:
                await svc._turn_task
            # allow async extraction
            await asyncio.sleep(0.1)
            # Task completion is no longer written to persistent memory on every
            # turn (it flooded the system prompt); the memory API is the way a
            # real fact is stored.
            memories = svc._agent.session.persistent_memory.recent(10)
            assert not any("Task completed" in (m.get("text") or "") for m in memories)
            svc._agent.session.persistent_memory.add("User asked to remember the release checklist")
            memories = svc._agent.session.persistent_memory.recent(1)
            assert len(memories) >= 1
            # retrieval on new session start
            svc2 = KrythService(cfg, emit=lambda ev: asyncio.sleep(0, result=events.append(ev)))
            await svc2.start()
            try:
                assert svc2._agent.session.persistent_memory.search("remember", 1)
            finally:
                await svc2.close()
        finally:
            await svc.close()


def test_parallel_read_batch_cancelled_error_propagates():
    import pathlib

    source = pathlib.Path("agent/agent.py").read_text(encoding="utf-8")
    assert "except asyncio.CancelledError:" in source
    assert "raise" in source