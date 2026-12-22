"""Regression tests for Phase 4 Set-of-Marks, WAL-safe compaction, and local evals."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from agent.agent import Agent
from agent.store import SessionEventLog
from benchmarks.local_eval import LOCAL_EVAL_TASKS, run_local_eval_suite
from client.response import StreamEvent, StreamEventType, TokenUsage, ToolCall
from config.config import Config
from context.compaction import ChatCompactor
from context.manager import ContextManager
from tools.browser.webview_tool import InternalBrowserTool
from tools.base import Tool, ToolInvocation, ToolKind, ToolResult


def test_session_event_log_uses_wal_and_preserves_raw_records_across_pruning(tmp_path: Path, monkeypatch):
    import context.manager as manager_module

    monkeypatch.setattr(manager_module, "get_data_dir", lambda: tmp_path)
    event_log = SessionEventLog("sess-wal-1", root=tmp_path / "sessions")
    verbose_terminal = (
        "Command: npm run test\n"
        + ("PASS src/item.test.ts\n" * 4000)
        + "Exit code: 0\n"
    )
    event_log.append_event("user_message", "Run tests", role="user")
    event_log.append_event("tool_result", verbose_terminal, role="tool", call_id="c1", tool_name="bash")

    assert event_log.journal_mode() == "wal"
    assert event_log.count_events() == 2

    ctx = ContextManager(Config(cwd=tmp_path), user_memory=None)
    ctx.PRUNE_PROTECT_TOKENS = 10
    ctx.PRUNE_MINIMUM_TOKENS = 5
    ctx.add_user_message("Run tests")
    ctx.add_tool_result("c1", verbose_terminal)
    ctx.add_user_message("Summarize")

    assert ctx.prune_tool_outputs() == 1
    compacted_msg = ctx._messages[1].content
    assert "[Compacted old tool output]" in compacted_msg
    assert "Command: npm run test" in compacted_msg
    assert "Full output remains at:" in compacted_msg

    # SQLite WAL event log remains completely untouched
    rows = event_log.read_events()
    assert len(rows) == 2
    assert rows[1]["content"] == verbose_terminal


@pytest.mark.asyncio
async def test_local_eval_suite_runs_cleanly(tmp_path: Path):
    assert 10 <= len(LOCAL_EVAL_TASKS) <= 15
    report = await run_local_eval_suite(tmp_root=tmp_path)
    assert report.pass_rate == 1.0, [r for r in report.results if not r.passed]
    assert report.avg_turns >= 1.0
    assert report.avg_latency_ms >= 0.0
    assert report.execution_metrics["executed_cases"] == len(LOCAL_EVAL_TASKS)
    assert report.execution_metrics["task_completion_rate"] == 1.0


@pytest.mark.asyncio
async def test_screenshot_mark_elements_forwards_som_flag(tmp_path: Path):
    tool = InternalBrowserTool(Config(cwd=tmp_path))
    seen: list[tuple[str, dict]] = []

    async def dispatch(action: str, params: dict) -> dict:
        seen.append((action, params))
        return {
            "ok": True,
            "url": "http://localhost:5173/canvas",
            "title": "Canvas View",
            "text": "Set-of-Marks viewport capture (1 marked elements)",
            "snapshot": '@e1 rect=(10,20,40x32) button#zoom "Zoom"',
        }

    tool.set_dispatcher(dispatch)
    res = await tool.execute(
        ToolInvocation(params={"action": "screenshot", "mark_elements": True}, cwd=tmp_path)
    )
    assert res.success
    assert seen[-1] == ("screenshot", {"mark_elements": True})
    assert "rect=(10,20,40x32)" in res.output
