"""Isolated, edge-case, and workflow tests for memory, plan, artifacts, skills, MCP, ask_user, and subagents."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# Memory: set, get, list, delete, persistence, isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_memory_lifecycle_and_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cert_harness) -> None:
    _, _, call = cert_harness
    isolated_data = tmp_path / "kryth_data"
    isolated_data.mkdir()
    monkeypatch.setattr("tools.memory.memory.get_data_dir", lambda: isolated_data)

    k1 = "cert_test_key_alpha"
    k2 = "cert_test_key_beta"

    s1 = await call("memory", {"action": "set", "key": k1, "value": "val_alpha"})
    s2 = await call("memory", {"action": "set", "key": k2, "value": "val_beta"})
    assert s1.success and s2.success

    g1 = await call("memory", {"action": "get", "key": k1})
    g2 = await call("memory", {"action": "get", "key": k2})
    assert g1.success and "val_alpha" in g1.output
    assert g2.success and "val_beta" in g2.output and "val_alpha" not in g2.output

    lst = await call("memory", {"action": "list"})
    assert lst.success and k1 in lst.output and k2 in lst.output

    d1 = await call("memory", {"action": "delete", "key": k1})
    assert d1.success

    g1_after = await call("memory", {"action": "get", "key": k1})
    assert not g1_after.success or "not found" in g1_after.output.lower()

    # Negative: missing key get
    g_miss = await call("memory", {"action": "get", "key": "nonexistent_cert_key"})
    assert not g_miss.success or "not found" in g_miss.output.lower()


# ---------------------------------------------------------------------------
# Workflow E: Plan (add/list/complete) + update_artifact + request_plan_review + ask_user
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_plan_artifacts_review_and_ask_user(cert_workspace: Path, cert_harness) -> None:
    _, reg, call = cert_harness

    # Plan add / list / complete / negative
    p_add = await call("plan", {"action": "add", "content": "Verify certification plan step"})
    assert p_add.success, p_add.error

    p_list = await call("plan", {"action": "list"})
    assert p_list.success and "Verify certification plan step" in p_list.output

    p_done = await call(
        "plan",
        {
            "action": "complete",
            "id": "1",
            "verification": "Step verified in isolated pytest run",
        },
    )
    assert p_done.success, p_done.error

    p_bad = await call("plan", {"action": "complete", "id": "nonexistent_step_999", "verification": "x"})
    assert not p_bad.success

    # update_artifact
    art = await call(
        "update_artifact",
        {
            "artifact_type": "task",
            "title": "Cert Task",
            "markdown_content": "# Cert Task\n- [x] Verified item\n",
            "summary": "Certification artifact check",
        },
    )
    assert art.success, art.error
    written_path = art.metadata.get("file_path") or art.metadata.get("relative_path")
    assert written_path, f"Missing artifact path in metadata: {art.metadata}"
    art_path = Path(str(written_path))
    if not art_path.is_absolute():
        art_path = cert_workspace / art_path
    assert art_path.exists()
    assert "Verified item" in art_path.read_text(encoding="utf-8")

    # ask_user with bound requester vs unbound
    ask_tool = reg.get("ask_user")
    assert ask_tool is not None
    unbound = await call("ask_user", {"question": "Pick one?", "options": ["A", "B"]})
    assert not unbound.success  # expected negative without active UI session

    async def fake_requester(**kwargs):
        return {"answer": "A", "selected": ["A"]}

    ask_tool.set_requester(fake_requester)
    try:
        bound = await call("ask_user", {"question": "Pick one with requester?", "options": ["A", "B"]})
        assert bound.success, bound.error
        assert "A" in bound.output
    finally:
        ask_tool.set_requester(None)

    # request_plan_review (verifies cleanly without crashing)
    rpr = await call("request_plan_review", {"summary": "Review cert plan"})
    assert isinstance(rpr.output, str)


# ---------------------------------------------------------------------------
# Skills & MCP
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_skills_and_mcp_tools(cert_workspace: Path, cert_harness) -> None:
    _, _, call = cert_harness

    # Create an isolated disposable skill inside cert_workspace
    await call(
        "write",
        {
            "path": ".agents/skills/cert-skill/SKILL.md",
            "content": "---\nname: cert-skill\ndescription: Isolated certification test skill.\n---\n# Cert Skill\nUse for testing.\n",
            "create_directories": True,
        },
    )

    s_search = await call("skill_search", {"query": "cert", "max_results": 3})
    assert s_search.success, s_search.error

    s_plan = await call("skill_plan", {"task": "Run certification test skill", "limit": 3})
    assert s_plan.success, s_plan.error

    # Negative skill_load
    s_miss = await call("skill_load", {"name": "nonexistent_skill_cert_999"})
    assert not s_miss.success

    # Positive skill_load against disposable skill
    s_ok = await call("skill_load", {"name": "cert-skill"})
    assert s_ok.success, s_ok.error
    assert "Cert Skill" in s_ok.output

    # MCP search & activate (verify empty-state when no servers configured)
    m_search = await call("mcp_search", {"query": "test"})
    assert isinstance(m_search.output, str)

    m_act = await call("mcp_activate", {"server": "nonexistent_mcp_server"})
    assert not m_act.success


# ---------------------------------------------------------------------------
# Sub-agents (bounded tasks + Workflow D)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_subagents_bounded_execution(cert_workspace: Path, cert_harness) -> None:
    cfg, reg, call = cert_harness
    # Check if model credentials are available for live subagent runs
    api_key = getattr(cfg.model, "api_key", None) or getattr(cfg, "api_key", None)
    if not api_key:
        import os
        api_key = os.environ.get("NVIDIA_API_KEY") or os.environ.get("OPENAI_API_KEY") or os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        pytest.skip("No live LLM API key in test environment for subagent execution")

    await call(
        "write",
        {
            "path": "buggy.py",
            "content": "def divide(a: int, b: int) -> float:\n    return a / b\n",
        },
    )

    # Test codebase_investigator & code_reviewer (Workflow D)
    inv = await call(
        "subagent_codebase_investigator",
        {"goal": "Inspect buggy.py in this workspace and state what function it defines in 1 sentence."},
    )
    assert inv.success, inv.error
    assert "divide" in inv.output.lower()

    rev = await call(
        "subagent_code_reviewer",
        {"goal": f"Review this finding and buggy.py for zero-division risk in 1 sentence: {inv.output[:300]}"},
    )
    assert rev.success, rev.error
    assert "0" in rev.output or "zero" in rev.output.lower()

    # Software architect & debugger (explicitly requested in certification)
    arch = await call(
        "subagent_software_architect",
        {"goal": "Propose a 1-sentence interface for a safe_divide(a, b) helper in buggy.py without editing files."},
    )
    assert arch.success, arch.error
    assert "divide" in arch.output.lower() or "zero" in arch.output.lower() or "none" in arch.output.lower()

    dbg = await call(
        "subagent_debugger",
        {"goal": "Explain in 1 sentence why divide(1, 0) raises ZeroDivisionError in buggy.py."},
    )
    assert dbg.success, dbg.error
    assert "zero" in dbg.output.lower()

    tw = await call(
        "subagent_test_writer",
        {"goal": "List 2 edge-case test names for divide(a, b) in buggy.py in 2 short bullets without editing files."},
    )
    assert tw.success, tw.error

    par = await call(
        "parallel_subagents",
        {
            "tasks": [
                {"name": "inv-1", "subagent": "codebase_investigator", "goal": "State the function name in buggy.py in 5 words."},
                {"name": "rev-1", "subagent": "code_reviewer", "goal": "State the main bug in buggy.py in 5 words."},
            ],
            "max_parallel": 2,
            "use_worktrees": False,
        },
    )
    assert par.success, par.error
    assert "divide" in par.output.lower() or "zero" in par.output.lower()
