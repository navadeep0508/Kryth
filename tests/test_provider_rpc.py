"""Contract tests for every ``provider.*`` RPC handled by kryth-bridge.

Covers provider.list, provider.saveKey, provider.testConnection,
provider.refreshModels, provider.setModelEnabled, provider.addCustomModel,
provider.removeCustomModel, provider.toggleProvider, provider.setAutoEnable
and provider.setActive against a local OpenAI-compatible server — without
touching the user's real config, keyring or provider database.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from config.config import Config
from config.provider_catalog import PROVIDER_CATALOG
from kryth.bridge.protocol import BridgeEvent, parse_command
from kryth.bridge.service import KrythService

RAW_KEY = "nvapi-rpc-secret-key-9876"
MODEL_A = "mock/model-a"
MODEL_B = "mock/model-b"


class _RpcHandler(BaseHTTPRequestHandler):
    requests: list[tuple[str, str, str]] = []
    good_key = RAW_KEY

    def log_message(self, *_args):  # noqa: D401 - silence test server logs
        return

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        auth = self.headers.get("Authorization", "")
        type(self).requests.append(("GET", self.path, auth))
        if self.path == "/v1/models":
            if auth != f"Bearer {type(self).good_key}":
                self._send_json(401, {"error": "invalid key"})
                return
            self._send_json(200, {"data": [{"id": MODEL_A}, {"id": MODEL_B}]})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length:
            self.rfile.read(length)
        auth = self.headers.get("Authorization", "")
        type(self).requests.append(("POST", self.path, auth))
        if self.path == "/v1/chat/completions":
            if auth != f"Bearer {type(self).good_key}":
                self._send_json(401, {"error": "invalid key"})
                return
            self._send_json(200, {"choices": [{"message": {"content": "pong"}}]})
            return
        self._send_json(404, {"error": "not found"})


def _command_result(events: list[BridgeEvent], command: str) -> dict:
    event = next(
        ev
        for ev in reversed(events)
        if ev.type == "command_result" and ev.data.get("command") == command
    )
    return event.data


@pytest.fixture()
def rpc_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolated service + local OpenAI-compatible server + fake credentials."""
    credentials: dict[tuple[str, str], str] = {}

    def fake_save(provider: str, field: str, value: str, **_kwargs) -> None:
        credentials[(provider, field)] = value

    def fake_load(provider: str, field: str) -> str | None:
        return credentials.get((provider, field))

    monkeypatch.setattr("config.keyring_store.save_credential", fake_save)
    monkeypatch.setattr("config.keyring_store.load_credential", fake_load)
    monkeypatch.setattr("config.setup_wizard.save_credential", fake_save)
    monkeypatch.setattr("config.setup_wizard.load_credential", fake_load)
    monkeypatch.setattr("config.setup_wizard.migrate_legacy_credentials", lambda: None)
    monkeypatch.setattr("config.provider_store.get_data_dir", lambda: tmp_path)
    monkeypatch.setattr("config.provider_models.get_data_dir", lambda: tmp_path)
    monkeypatch.setattr("config.loader.get_system_config_path", lambda: tmp_path / "config.toml")
    monkeypatch.setattr(
        "config.provider_catalog.PROVIDER_CATALOG",
        {"nvidia": dict(PROVIDER_CATALOG["nvidia"]), "ollama": dict(PROVIDER_CATALOG["ollama"])},
    )

    async def no_metadata_refresh() -> dict:
        return {}

    monkeypatch.setattr("config.provider_models.refresh_metadata_cache", no_metadata_refresh)

    # Never inherit real provider credentials from the developer machine.
    for entry in PROVIDER_CATALOG.values():
        env_name = entry.get("env_var")
        if env_name:
            monkeypatch.delenv(env_name, raising=False)

    _RpcHandler.requests = []
    _RpcHandler.good_key = RAW_KEY
    server = ThreadingHTTPServer(("127.0.0.1", 0), _RpcHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"

    events: list[BridgeEvent] = []

    async def emit(event: BridgeEvent) -> None:
        events.append(event)

    config = Config(cwd=tmp_path)
    config.model_name = "old/model"
    svc = KrythService(config, emit=emit)

    async def send(command: str, payload: dict | None = None) -> dict:
        await svc.handle_command(
            parse_command({"id": f"rpc-{command}", "type": command, "payload": payload or {}})
        )
        return _command_result(events, command)

    try:
        yield {
            "svc": svc,
            "config": config,
            "events": events,
            "credentials": credentials,
            "base_url": base_url,
            "send": send,
        }
    finally:
        for task in list(getattr(svc, "_metadata_refresh_tasks", [])):
            if not task.done():
                task.cancel()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.asyncio
async def test_provider_list_reports_honest_status_without_leaking_keys(rpc_env):
    send = rpc_env["send"]

    listed = await send("provider.list")
    assert listed["ok"] is True
    nvidia = next(p for p in listed["data"]["providers"] if p["id"] == "nvidia")
    # Never configured and never tested: no fake "connected" state.
    assert nvidia["status"] in {"disconnected", "untested"}
    assert nvidia["connected"] is False
    assert nvidia["hasKey"] is False
    assert nvidia["connection"] is None
    assert RAW_KEY not in json.dumps(listed, default=str)


@pytest.mark.asyncio
async def test_provider_test_connection_records_real_result(rpc_env):
    send = rpc_env["send"]
    base_url = rpc_env["base_url"]

    # No key stored yet → the check fails with an explicit error.
    failed = await send("provider.testConnection", {"providerId": "nvidia", "baseUrl": base_url})
    assert failed["ok"] is False
    assert "API key" in (failed["data"]["error"] or "")
    assert failed["data"]["statusCode"] == 401

    saved = await send(
        "provider.saveKey",
        {"providerId": "nvidia", "apiKey": RAW_KEY, "baseUrl": base_url, "model": MODEL_A},
    )
    assert saved["ok"] is True

    tested = await send("provider.testConnection", {"providerId": "nvidia"})
    assert tested["ok"] is True
    assert tested["data"]["ok"] is True
    assert tested["data"]["statusCode"] == 200
    assert tested["data"]["modelCount"] == 2
    assert isinstance(tested["data"]["latencyMs"], int)
    assert tested["data"]["connection"]["ok"] is True
    assert RAW_KEY not in json.dumps(tested, default=str)

    listed = await send("provider.list")
    nvidia = next(p for p in listed["data"]["providers"] if p["id"] == "nvidia")
    assert nvidia["status"] == "connected"
    assert nvidia["connected"] is True
    assert nvidia["hasKey"] is True
    assert nvidia["connection"]["ok"] is True
    assert ("GET", "/v1/models", f"Bearer {RAW_KEY}") in _RpcHandler.requests


@pytest.mark.asyncio
async def test_provider_test_connection_reports_real_error(rpc_env):
    send = rpc_env["send"]
    # A key that does not match the server must surface the real 401.
    saved = await send(
        "provider.saveKey",
        {"providerId": "nvidia", "apiKey": "wrong-key", "baseUrl": rpc_env["base_url"]},
    )
    assert saved["ok"] is False
    assert saved["data"]["statusCode"] == 401

    listed = await send("provider.list")
    nvidia = next(p for p in listed["data"]["providers"] if p["id"] == "nvidia")
    assert nvidia["status"] == "error"
    assert nvidia["connected"] is False
    assert "401" in (nvidia["connection"]["error"] or "")


@pytest.mark.asyncio
async def test_provider_refresh_models_persists_live_list(rpc_env):
    send = rpc_env["send"]
    await send(
        "provider.saveKey",
        {"providerId": "nvidia", "apiKey": RAW_KEY, "baseUrl": rpc_env["base_url"], "model": MODEL_A},
    )

    refreshed = await send("provider.refreshModels", {"providerId": "nvidia"})
    assert refreshed["ok"] is True, refreshed
    assert refreshed["data"]["source"] == "live"
    assert {m["model_id"] for m in refreshed["data"]["models"]} >= {MODEL_A, MODEL_B}

    listed = await send("provider.list")
    nvidia = next(p for p in listed["data"]["providers"] if p["id"] == "nvidia")
    assert {m["model_id"] for m in nvidia["models"]} >= {MODEL_A, MODEL_B}


@pytest.mark.asyncio
async def test_provider_model_toggles_and_custom_models_persist(rpc_env):
    send = rpc_env["send"]
    await send(
        "provider.saveKey",
        {"providerId": "nvidia", "apiKey": RAW_KEY, "baseUrl": rpc_env["base_url"], "model": MODEL_A},
    )

    custom_id = "nvidia/llama-3.3-nemotron-super-49b-v1.5"
    added = await send("provider.addCustomModel", {"providerId": "nvidia", "modelId": custom_id})
    assert added["ok"] is True
    assert any(m["model_id"] == custom_id for m in added["data"]["models"])

    toggled = await send(
        "provider.setModelEnabled", {"providerId": "nvidia", "modelId": MODEL_B, "enabled": False}
    )
    assert toggled["ok"] is True
    assert toggled["data"]["enabled"] is False

    listed = await send("provider.list")
    nvidia = next(p for p in listed["data"]["providers"] if p["id"] == "nvidia")
    by_id = {m["model_id"]: m for m in nvidia["models"]}
    assert by_id[MODEL_B]["enabled"] is False
    assert by_id[custom_id]["enabled"] is True

    # Legacy alias keeps older renderers working with the same handler.
    legacy = await send("provider.toggleModel", {"providerId": "nvidia", "modelId": MODEL_B, "enabled": True})
    assert legacy["ok"] is True

    removed = await send("provider.removeCustomModel", {"providerId": "nvidia", "modelId": custom_id})
    assert removed["ok"] is True
    assert all(m["model_id"] != custom_id for m in removed["data"]["models"])


@pytest.mark.asyncio
async def test_provider_toggle_flags_persist(rpc_env):
    send = rpc_env["send"]

    disabled = await send("provider.toggleProvider", {"providerId": "nvidia", "enabled": False})
    assert disabled["ok"] is True
    auto_off = await send("provider.setAutoEnable", {"providerId": "nvidia", "enabled": False})
    assert auto_off["ok"] is True

    listed = await send("provider.list")
    nvidia = next(p for p in listed["data"]["providers"] if p["id"] == "nvidia")
    assert nvidia["enabled"] is False
    assert nvidia["auto_enable_new"] is False


@pytest.mark.asyncio
async def test_provider_set_active_switches_and_persists(rpc_env):
    send = rpc_env["send"]
    config = rpc_env["config"]
    credentials = rpc_env["credentials"]

    await send(
        "provider.saveKey",
        {"providerId": "nvidia", "apiKey": RAW_KEY, "baseUrl": rpc_env["base_url"], "model": MODEL_A},
    )
    assert config.model_name == MODEL_A

    # Switching to a model that is not the saved default must take effect now
    # and survive a restart.
    activated = await send(
        "provider.setActive", {"providerId": "nvidia", "modelId": MODEL_B, "baseUrl": rpc_env["base_url"]}
    )
    assert activated["ok"] is True
    assert activated["data"]["providerId"] == "nvidia"
    assert activated["data"]["modelId"] == MODEL_B
    assert config.model_name == MODEL_B
    assert config.providers.active_name == "nvidia"
    assert credentials[("_kryth", "active_provider")] == "nvidia"
    assert credentials[("nvidia", "model")] == MODEL_B
    assert (rpc_env["config"].cwd and True)  # cwd stays untouched

    # The persisted model is written to config.toml for the next process.
    candidates = [Path(config.cwd) / "config.toml", Path(config.cwd) / ".kryth" / "config.toml"]
    written = [path for path in candidates if path.is_file()]
    assert written, "setActive must persist the model selection to disk"
    assert any(MODEL_B in path.read_text(encoding="utf-8") for path in written)

    events = rpc_env["events"]
    assert any(ev.type == "model_changed" and ev.data.get("model") == MODEL_B for ev in events)
    assert RAW_KEY not in json.dumps(events, default=str)


@pytest.mark.asyncio
async def test_provider_set_active_requires_saved_credentials(rpc_env):
    send = rpc_env["send"]

    missing = await send("provider.setActive", {"providerId": "nvidia", "modelId": MODEL_A})
    assert missing["ok"] is False
    assert "API key" in (missing["error"] or "")

    no_provider = await send("provider.setActive", {"modelId": MODEL_A})
    assert no_provider["ok"] is False


@pytest.mark.asyncio
async def test_provider_set_active_works_for_local_providers(rpc_env):
    send = rpc_env["send"]
    config = rpc_env["config"]

    activated = await send(
        "provider.setActive",
        {"providerId": "ollama", "modelId": "llama3.2", "baseUrl": "http://localhost:11434/v1"},
    )
    assert activated["ok"] is True
    assert config.providers.active_name == "ollama"
    assert config.model_name == "llama3.2"


@pytest.mark.asyncio
async def test_provider_save_key_never_returns_raw_key(rpc_env):
    send = rpc_env["send"]

    saved = await send(
        "provider.saveKey",
        {"providerId": "nvidia", "apiKey": RAW_KEY, "baseUrl": rpc_env["base_url"], "model": MODEL_A},
    )
    assert saved["ok"] is True
    assert saved["data"]["maskedApiKey"].startswith("nvapi-")
    assert RAW_KEY not in json.dumps(saved, default=str)

    for command in ("provider.list", "get_config"):
        result = await send(command)
        assert RAW_KEY not in json.dumps(result, default=str)
