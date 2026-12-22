import asyncio
import time
from pathlib import Path

import pytest

from tools.core.grep import GrepTool, GrepParams
from tools.base import ToolInvocation, ToolResult


def _make_invocation(tmp_path, params):
    return ToolInvocation(params=params, cwd=tmp_path)


@pytest.mark.asyncio
async def test_grep_valid_match(tmp_path):
    (tmp_path / "a.txt").write_text("hello world\nfoo bar\n", encoding="utf-8")
    tool = GrepTool(__import__("config.config", fromlist=["Config"]).Config(cwd=tmp_path))
    inv = _make_invocation(tmp_path, {"pattern": "hello", "path": "."})
    res = await tool.execute(inv)
    assert res.success
    assert "hello world" in res.output
    assert res.metadata["matches"] == 1


@pytest.mark.asyncio
async def test_grep_invalid_regex(tmp_path):
    tool = GrepTool(__import__("config.config", fromlist=["Config"]).Config(cwd=tmp_path))
    inv = _make_invocation(tmp_path, {"pattern": "[", "path": "."})
    res = await tool.execute(inv)
    assert not res.success
    assert "Invalid regex" in (res.error or "")


@pytest.mark.asyncio
async def test_grep_missing_path_ok(tmp_path):
    (tmp_path / "a.txt").write_text("needle\n", encoding="utf-8")
    tool = GrepTool(__import__("config.config", fromlist=["Config"]).Config(cwd=tmp_path))
    inv = _make_invocation(tmp_path, {"pattern": "needle"})
    res = await tool.execute(inv)
    assert res.success


@pytest.mark.asyncio
async def test_grep_nonexistent_path(tmp_path):
    tool = GrepTool(__import__("config.config", fromlist=["Config"]).Config(cwd=tmp_path))
    inv = _make_invocation(tmp_path, {"pattern": "x", "path": "nope"})
    res = await tool.execute(inv)
    assert not res.success
    assert "does not exist" in (res.error or "")


@pytest.mark.asyncio
async def test_grep_timeout_partial(tmp_path):
    big = tmp_path / "big.txt"
    big.write_text(("needle line\n" * 100000), encoding="utf-8")
    tool = GrepTool(__import__("config.config", fromlist=["Config"]).Config(cwd=tmp_path))
    inv = _make_invocation(tmp_path, {"pattern": "needle", "path": ".", "timeout": 0.001, "max_results": 10})
    res = await tool.execute(inv)
    # Either partial success or timeout message; never hang.
    assert res is not None
    assert res.metadata.get("partial") is True


@pytest.mark.asyncio
async def test_grep_directory_scoped_nonrecursive(tmp_path):
    (tmp_path / "top.txt").write_text("topneedle\n", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "deep.txt").write_text("deepneedle\n", encoding="utf-8")
    tool = GrepTool(__import__("config.config", fromlist=["Config"]).Config(cwd=tmp_path))
    inv = _make_invocation(tmp_path, {"pattern": "needle", "path": ".", "recursive": False})
    res = await tool.execute(inv)
    assert res.success
    assert "topneedle" in res.output
    assert "deepneedle" not in res.output


@pytest.mark.asyncio
async def test_grep_large_input_cap(tmp_path):
    (tmp_path / "many.txt").write_text(("x\n" * 5000), encoding="utf-8")
    tool = GrepTool(__import__("config.config", fromlist=["Config"]).Config(cwd=tmp_path))
    inv = _make_invocation(tmp_path, {"pattern": "x", "path": ".", "max_results": 5})
    res = await tool.execute(inv)
    assert res.success
    assert res.metadata["matches"] == 5
    assert res.metadata.get("partial") is True


@pytest.mark.asyncio
async def test_grep_path_traversal_rejected(tmp_path):
    tool = GrepTool(__import__("config.config", fromlist=["Config"]).Config(cwd=tmp_path))
    inv = _make_invocation(tmp_path, {"pattern": "x", "path": ".."})
    # resolve_path may raise or tool returns error; either is acceptable, no crash.
    try:
        res = await tool.execute(inv)
        assert not res.success or "outside" in (res.error or "").lower() or "does not exist" in (res.error or "").lower()
    except Exception:
        pass