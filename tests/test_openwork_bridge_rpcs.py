from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from config.config import Config
from kryth.bridge.protocol import CommandRequest
from kryth.bridge.service import KrythService


def _make_service(tmp_path: Path) -> tuple[KrythService, list[tuple[str, dict]]]:
    (tmp_path / ".kryth").mkdir(parents=True, exist_ok=True)
    cfg = Config(cwd=tmp_path)
    emitted: list[tuple[str, dict]] = []

    async def _capture(event) -> None:
        emitted.append((event.type, event.data or {}))

    svc = KrythService(cfg, _capture)
    return svc, emitted


def test_bridge_skill_install_toggle_list_remove(tmp_path: Path) -> None:
    svc, emitted = _make_service(tmp_path)

    async def _run() -> None:
        assert await svc.handle_command(
            CommandRequest(
                type="install_skill",
                payload={"name": "demo-skill", "content": "# Demo\n", "scope": "project"},
                id="1",
            )
        )
        assert (tmp_path / ".agents" / "skills" / "demo-skill" / "SKILL.md").is_file()

        assert await svc.handle_command(
            CommandRequest(type="toggle_skill", payload={"name": "demo-skill", "enabled": False}, id="2")
        )
        assert "demo-skill" in svc.config.skills.disabled

        assert await svc.handle_command(CommandRequest(type="list_skills", payload={}, id="3"))
        list_evt = [d for t, d in emitted if t == "command_result" and d.get("command") == "list_skills"][-1]
        assert list_evt["ok"] is True
        skills = list_evt["data"]["skills"]
        assert any(s["name"] == "demo-skill" and s["enabled"] is False for s in skills)

        assert await svc.handle_command(
            CommandRequest(type="remove_skill", payload={"name": "demo-skill"}, id="4")
        )
        assert not (tmp_path / ".agents" / "skills" / "demo-skill").exists()

    asyncio.run(_run())


def test_bridge_mcp_crud_and_memories(tmp_path: Path) -> None:
    svc, emitted = _make_service(tmp_path)

    async def _run() -> None:
        assert await svc.handle_command(
            CommandRequest(
                type="add_mcp",
                payload={"name": "local-echo", "transport": "stdio", "command": "echo", "args": ["hi"]},
                id="10",
            )
        )
        assert "local-echo" in svc.config.mcp_servers

        assert await svc.handle_command(
            CommandRequest(type="toggle_mcp", payload={"name": "local-echo", "enabled": False}, id="11")
        )
        assert svc.config.mcp_servers["local-echo"].enabled is False

        assert await svc.handle_command(CommandRequest(type="list_mcp", payload={}, id="12"))
        mcp_evt = [d for t, d in emitted if t == "command_result" and d.get("command") == "list_mcp"][-1]
        assert any(c["name"] == "local-echo" and c["enabled"] is False for c in mcp_evt["data"]["clients"])

        assert await svc.handle_command(
            CommandRequest(type="remove_mcp", payload={"name": "local-echo"}, id="13")
        )
        assert "local-echo" not in svc.config.mcp_servers

        # SQLite FTS5 memories
        from tools.memory.store import PersistentMemoryStore

        mem_store = PersistentMemoryStore(tmp_path)
        mem_id = mem_store.add("OpenWork frontend uses krythClient", tags="ui")
        assert mem_id is not None

        assert await svc.handle_command(
            CommandRequest(type="search_memories", payload={"query": "krythClient"}, id="14")
        )
        mem_evt = [d for t, d in emitted if t == "command_result" and d.get("command") == "search_memories"][-1]
        assert mem_evt["ok"] is True
        assert any("krythClient" in m["text"] for m in mem_evt["data"]["memories"])

        assert await svc.handle_command(
            CommandRequest(type="delete_memory", payload={"id": mem_id}, id="15")
        )
        del_evt = [d for t, d in emitted if t == "command_result" and d.get("command") == "delete_memory"][-1]
        assert del_evt["ok"] is True

    asyncio.run(_run())
