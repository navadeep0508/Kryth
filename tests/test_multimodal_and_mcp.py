import asyncio
from types import SimpleNamespace

from config.config import Config
from context.manager import ContextManager
from kryth.bridge.service import KrythService


def test_context_manager_formats_multimodal_image_url_blocks():
    cfg = Config()
    cm = ContextManager(cfg, user_memory=None, tools=[])
    cm.add_user_message(
        "Describe this screenshot",
        images=[{"name": "shot.png", "data_url": "data:image/png;base64,AAAA"}],
    )
    msgs = cm.get_messages()
    user_msg = msgs[-1]
    assert user_msg["role"] == "user"
    assert isinstance(user_msg["content"], list)
    assert user_msg["content"][0] == {"type": "text", "text": "Describe this screenshot"}
    assert user_msg["content"][1] == {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64,AAAA"},
    }


def test_bridge_service_mcp_add_toggle_remove(tmp_path, monkeypatch):
    from config import loader

    config_path = tmp_path / "config.toml"
    monkeypatch.setattr(loader, "get_system_config_path", lambda: config_path)
    monkeypatch.setattr(loader, "_get_project_config", lambda _cwd: None)

    cfg = Config(cwd=tmp_path)
    emitted = []

    async def fake_emit(event):
        emitted.append(event)

    service = KrythService(cfg, emit=fake_emit)
    service._agent = SimpleNamespace(session=None)  # type: ignore[assignment]

    async def scenario():
        await service._handle_add_mcp(
            {"name": "mem", "command": "npx", "args": ["-y", "server-mem"], "enabled": False},
            "r1",
        )
        assert "mem" in cfg.mcp_servers
        await service._handle_toggle_mcp({"name": "mem", "enabled": False}, "r2")
        assert cfg.mcp_servers["mem"].enabled is False
        await service._handle_remove_mcp({"name": "mem"}, "r3")
        assert "mem" not in cfg.mcp_servers

    asyncio.run(scenario())
    assert any(ev.type == "command_result" and ev.data.get("command") == "add_mcp" and ev.data.get("ok") for ev in emitted)
    assert any(ev.type == "command_result" and ev.data.get("command") == "remove_mcp" and ev.data.get("ok") for ev in emitted)
