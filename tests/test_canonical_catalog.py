"""Tests for canonical Skills/MCP records, deduplication and mutation contracts."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from config import loader
from config.config import Config, MCPServerConfig
from kryth.bridge.canonical import (
    canonical_id,
    canonical_mcp,
    canonical_skill,
    dedupe_canonical,
    normalize_mcp_status,
    slugify,
)
from kryth.bridge.protocol import CommandRequest
from kryth.bridge.service import KrythService


def _isolated_config_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_dir = tmp_path / "app_cfg"
    data_dir = tmp_path / "app_data"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(loader, "get_config_dir", lambda: cfg_dir)
    monkeypatch.setattr(loader, "get_system_config_path", lambda: cfg_dir / "config.toml")
    monkeypatch.setattr(loader, "_get_project_config", lambda _cwd: None)
    monkeypatch.setattr(loader, "get_data_dir", lambda: data_dir)


def test_skill_canonical_id_and_source_mapping():
    builtin = canonical_skill({"name": "python", "scope": "builtin", "enabled": True})
    assert builtin["id"] == "skill:builtin:python"
    assert builtin["kind"] == "skill"
    assert builtin["source"] == "builtin"
    assert builtin["status"] == "ready"
    assert builtin["error"] is None

    workspace = canonical_skill({"name": "code-review", "scope": "project", "enabled": False})
    assert workspace["id"] == "skill:workspace:code-review"
    assert workspace["status"] == "disabled"

    global_skill = canonical_skill({"name": "My Skill", "scope": "user", "enabled": True})
    assert global_skill["id"] == "skill:global:my-skill"
    assert global_skill["source"] == "global"

    errored = canonical_skill({"name": "bad", "scope": "workspace", "enabled": True, "error": "parse failed"})
    assert errored["status"] == "error"
    assert errored["error"] == "parse failed"


def test_mcp_canonical_id_and_status_mapping():
    connected = canonical_mcp({"name": "Filesystem", "enabled": True, "status": "connected"})
    assert connected["id"] == "mcp:global:filesystem"
    assert connected["kind"] == "mcp"
    assert connected["source"] == "global"
    assert connected["status"] == "ready"
    assert connected["connected"] is True
    assert connected["raw_status"] == "connected"

    assert normalize_mcp_status("disconnected", enabled=True) == "disconnected"
    assert normalize_mcp_status("connected", enabled=False) == "ready"
    assert normalize_mcp_status("connecting", enabled=True) == "connecting"
    assert normalize_mcp_status("error", enabled=True) == "error"
    assert normalize_mcp_status("disconnected", enabled=True, auth_required=True) == "auth_required"
    assert normalize_mcp_status("disabled", enabled=False) == "disconnected"

    errored = canonical_mcp({"name": "fs", "enabled": True, "status": "error", "last_error": "boom"})
    assert errored["status"] == "error"
    assert errored["error"] == "boom"


def test_dedupe_is_deterministic_and_reports_conflicts():
    records = [
        canonical_skill({"name": "zeta", "scope": "workspace", "enabled": True}),
        canonical_skill({"name": "alpha", "scope": "builtin", "enabled": True}),
        canonical_skill({"name": "beta", "scope": "user", "enabled": True}),
    ]
    first, conflicts = dedupe_canonical(records)
    second, _ = dedupe_canonical(reversed(records))
    assert not conflicts
    assert [r["id"] for r in first] == ["skill:workspace:zeta", "skill:global:beta", "skill:builtin:alpha"]
    # Same canonical id from two inputs: exactly one record and a conflict report.
    duplicate = canonical_skill({"name": "zeta", "scope": "workspace", "enabled": False, "description": "different"})
    merged, merge_conflicts = dedupe_canonical([*records, duplicate])
    assert len([r for r in merged if r["id"] == "skill:workspace:zeta"]) == 1
    assert len(merge_conflicts) == 1
    assert merge_conflicts[0]["id"] == "skill:workspace:zeta"
    # Stable order regardless of input order.
    assert [r["id"] for r in second] == [r["id"] for r in first]


def test_slugify_and_canonical_id_edge_cases():
    assert slugify("  My_Skill.v2 ") == "my_skill.v2"
    assert slugify("") == "unnamed"
    assert canonical_id("mcp", "global", "filesystem") == "mcp:global:filesystem"


def test_bridge_list_payloads_are_canonical_and_deduplicated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    skill_dir = tmp_path / ".agents" / "skills" / "alpha-skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: alpha-skill\ndescription: Alpha\n---\n\nBody\n", encoding="utf-8"
    )

    cfg = Config(
        cwd=tmp_path,
        mcp_servers={
            "fs": MCPServerConfig(command="npx", args=["-y", "fs"], enabled=True),
            "remote": MCPServerConfig(url="https://example.com/mcp", enabled=False),
        },
    )
    emitted = []

    async def fake_emit(event):
        emitted.append(event)

    service = KrythService(cfg, emit=fake_emit)
    service._agent = SimpleNamespace(
        session=SimpleNamespace(
            context_manager=SimpleNamespace(refresh_system_prompt=lambda _t=None: None),
            tool_registry=SimpleNamespace(get_tools=lambda: [], deactivate_mcp_server=lambda _n: None),
            mcp_manager=SimpleNamespace(
                clients=[],
                get_catalog_summary=lambda: [],
                get_client=lambda _n: None,
                active_stdio_count=lambda: 0,
                disconnect_server=lambda _n: asyncio.sleep(0),
                connect_server=None,
            ),
        )
    )  # type: ignore[assignment]

    async def scenario():
        await service.handle_command(CommandRequest(type="list_skills", id="ls", payload={}))
        await service.handle_command(CommandRequest(type="list_mcp", id="lm", payload={}))

    asyncio.run(scenario())
    skills_evt = next(e for e in emitted if e.request_id == "ls")
    mcp_evt = next(e for e in emitted if e.request_id == "lm")

    skills = skills_evt.data["data"]["skills"]
    ids = [s["id"] for s in skills]
    assert len(ids) == len(set(ids))
    alpha = next(s for s in skills if s["name"] == "alpha-skill")
    assert alpha["id"] == "skill:workspace:alpha-skill"
    assert alpha["status"] == "ready"
    assert "conflicts" in skills_evt.data["data"]

    mcp_items = mcp_evt.data["data"]["clients"]
    mcp_ids = [m["id"] for m in mcp_items]
    assert len(mcp_ids) == len(set(mcp_ids))
    fs = next(m for m in mcp_items if m["name"] == "fs")
    assert fs["kind"] == "mcp"
    assert fs["source"] == "global"
    assert fs["status"] in {"disconnected", "connecting", "auth_required", "ready", "error"}
    remote = next(m for m in mcp_items if m["name"] == "remote")
    assert remote["enabled"] is False
    assert remote["status"] == "disconnected"
    assert "conflicts" in mcp_evt.data["data"]


def test_mutation_responses_use_standard_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _isolated_config_env(tmp_path, monkeypatch)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    skill_dir = tmp_path / ".agents" / "skills" / "alpha-skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("---\nname: alpha-skill\n---\n", encoding="utf-8")

    cfg = Config(cwd=tmp_path)
    emitted = []

    async def fake_emit(event):
        emitted.append(event)

    service = KrythService(cfg, emit=fake_emit)
    service._agent = SimpleNamespace(
        session=SimpleNamespace(
            context_manager=SimpleNamespace(refresh_system_prompt=lambda _t=None: None),
            tool_registry=SimpleNamespace(get_tools=lambda: [], deactivate_mcp_server=lambda _n: None),
            mcp_manager=SimpleNamespace(
                clients=[],
                get_catalog_summary=lambda: [],
                get_client=lambda _n: None,
                active_stdio_count=lambda: 0,
                disconnect_server=lambda _n: asyncio.sleep(0),
            ),
        )
    )  # type: ignore[assignment]

    async def scenario():
        await service.handle_command(
            CommandRequest(type="toggle_skill", id="t1", payload={"name": "alpha-skill", "enabled": False})
        )
        await service.handle_command(
            CommandRequest(type="toggle_skill", id="t2", payload={"name": "", "enabled": False})
        )
        await service.handle_command(
            CommandRequest(type="install_skill", id="i1", payload={"name": "beta-skill", "content": "---\nname: beta-skill\n---\n"})
        )
        await service.handle_command(CommandRequest(type="remove_skill", id="r1", payload={"name": "beta-skill"}))
        await service.handle_command(CommandRequest(type="remove_skill", id="r2", payload={"name": "missing-skill"}))
        await service.handle_command(
            CommandRequest(type="add_mcp", id="a1", payload={"name": "fs", "command": "npx", "args": ["-y", "fs"]})
        )
        await service.handle_command(
            CommandRequest(type="toggle_mcp", id="tm1", payload={"name": "fs", "enabled": False})
        )
        await service.handle_command(
            CommandRequest(type="toggle_mcp", id="tm2", payload={"name": "nope", "enabled": True})
        )
        await service.handle_command(
            CommandRequest(type="disconnect_mcp", id="d1", payload={"name": "fs"})
        )
        await service.handle_command(CommandRequest(type="reload_skills", id="rs1", payload={}))

    asyncio.run(scenario())

    by_id = {e.request_id: e.data for e in emitted if e.type == "command_result" and e.request_id}
    for rid in ("t1", "i1", "r1", "a1", "tm1", "d1"):
        assert "data" in by_id[rid], rid
        payload = by_id[rid]["data"]
        assert payload["ok"] is True, rid
        assert payload["errorCode"] is None, rid
        assert isinstance(payload["item"], dict), rid
        assert isinstance(payload["message"], str) and payload["message"], rid
        assert payload["item"]["id"].split(":")[0] in {"skill", "mcp"}
    for rid in ("t2", "r2", "tm2"):
        assert "data" in by_id[rid], rid
        payload = by_id[rid]["data"]
        assert payload["ok"] is False, rid
        assert isinstance(payload["errorCode"], str) and payload["errorCode"], rid
        assert by_id[rid]["ok"] is False, rid
        assert isinstance(payload["message"], str) and payload["message"], rid
    assert by_id["t1"]["data"]["item"]["id"] == "skill:workspace:alpha-skill"
    assert by_id["t1"]["data"]["item"]["enabled"] is False
    assert by_id["a1"]["data"]["item"]["id"] == "mcp:global:fs"
    assert by_id["rs1"]["command"] == "list_skills"
    assert by_id["rs1"]["ok"] is True
    names = [s["name"] for s in by_id["rs1"]["data"]["skills"]]
    assert "beta-skill" not in names
