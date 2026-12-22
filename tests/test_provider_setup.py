"""End-to-end provider setup flow against a local OpenAI-compatible server.

Covers Test & Save (provider.saveKey), Test Connection (provider.test),
provider.list and get_config without touching the user's real config,
credentials or provider database.
"""

from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace

import pytest

from config.config import Config
from config.provider_catalog import PROVIDER_CATALOG
from kryth.bridge.protocol import BridgeEvent, parse_command
from kryth.bridge.service import KrythService


RAW_KEY = "nvapi-test-secret-key-1234"
MODEL_A = "mock/model-a"
MODEL_B = "mock/model-b"


class _ProviderHandler(BaseHTTPRequestHandler):
    requests: list[tuple[str, str, str]] = []
    delay = 0.5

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
        time.sleep(self.delay)
        auth = self.headers.get("Authorization", "")
        type(self).requests.append(("GET", self.path, auth))
        if self.path == "/v1/models":
            if auth != f"Bearer {RAW_KEY}":
                self._send_json(401, {"error": "invalid key"})
                return
            self._send_json(200, {"data": [{"id": MODEL_A}, {"id": MODEL_B}]})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length:
            self.rfile.read(length)
        time.sleep(self.delay)
        auth = self.headers.get("Authorization", "")
        type(self).requests.append(("POST", self.path, auth))
        if self.path == "/v1/chat/completions":
            if auth != f"Bearer {RAW_KEY}":
                self._send_json(401, {"error": "invalid key"})
                return
            self._send_json(200, {"choices": [{"message": {"content": "pong"}}]})
            return
        self._send_json(404, {"error": "not found"})


def _command_result(events: list[BridgeEvent], command: str) -> dict:
    event = next(
        ev for ev in events if ev.type == "command_result" and ev.data.get("command") == command
    )
    return event.data


@pytest.mark.asyncio
async def test_provider_setup_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    credentials: dict[tuple[str, str], str] = {}

    def fake_save(provider: str, field: str, value: str, **_kwargs) -> None:
        credentials[(provider, field)] = value

    def fake_load(provider: str, field: str) -> str | None:
        return credentials.get((provider, field))

    # Never write credentials to the OS keyring or the user's config/data dirs.
    monkeypatch.setattr("config.keyring_store.save_credential", fake_save)
    monkeypatch.setattr("config.keyring_store.load_credential", fake_load)
    monkeypatch.setattr("config.setup_wizard.save_credential", fake_save)
    monkeypatch.setattr("config.setup_wizard.load_credential", fake_load)
    monkeypatch.setattr("config.setup_wizard.migrate_legacy_credentials", lambda: None)
    monkeypatch.setattr("config.provider_store.get_data_dir", lambda: tmp_path)
    monkeypatch.setattr("config.provider_models.get_data_dir", lambda: tmp_path)
    monkeypatch.setattr(
        "config.provider_catalog.PROVIDER_CATALOG",
        {"nvidia": dict(PROVIDER_CATALOG["nvidia"])},
    )

    async def slow_metadata_refresh() -> dict:
        await asyncio.sleep(5)
        return {}

    monkeypatch.setattr("config.provider_models.refresh_metadata_cache", slow_metadata_refresh)

    _ProviderHandler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ProviderHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"

    events: list[BridgeEvent] = []

    async def emit(event: BridgeEvent) -> None:
        events.append(event)

    config = Config(cwd=tmp_path)
    config.model_name = "old/model"
    svc = KrythService(config, emit=emit)
    try:
        started = time.monotonic()
        await svc.handle_command(
            parse_command(
                {
                    "id": "save-1",
                    "type": "provider.saveKey",
                    "payload": {
                        "providerId": "nvidia",
                        "apiKey": RAW_KEY,
                        "baseUrl": base_url,
                        "protocol": "openai-compat",
                        "model": MODEL_A,
                    },
                }
            )
        )
        elapsed = time.monotonic() - started

        saved = _command_result(events, "provider.saveKey")
        assert saved["ok"] is True
        assert saved["data"]["ok"] is True
        assert saved["data"]["statusCode"] == 200
        assert saved["data"]["modelsCount"] == 2
        assert {m["model_id"] for m in saved["data"]["models"]} == {MODEL_A, MODEL_B}
        assert saved["data"]["maskedApiKey"].startswith("nvapi-")
        assert RAW_KEY not in json.dumps(saved, default=str)
        # Both HTTP calls take 0.5s and the metadata refresh sleeps 5s:
        # this only completes quickly if probe/discovery run in parallel and
        # metadata refresh is not awaited.
        assert elapsed < 2.0, f"saveKey took {elapsed:.2f}s"

        assert credentials[("nvidia", "api_key")] == RAW_KEY
        assert credentials[("nvidia", "model")] == MODEL_A
        assert config.model_name == MODEL_A
        assert config.providers.active_name == "nvidia"

        # Test Connection uses a lightweight GET /models check with the saved
        # base URL and key without resending them.
        await svc.handle_command(
            parse_command(
                {
                    "id": "test-1",
                    "type": "provider.testConnection",
                    "payload": {"providerId": "nvidia", "modelId": MODEL_A},
                }
            )
        )
        tested = _command_result(events, "provider.testConnection")
        assert tested["ok"] is True
        assert tested["data"]["ok"] is True
        assert tested["data"]["statusCode"] == 200
        assert tested["data"]["modelId"] == MODEL_A
        assert tested["data"]["modelCount"] == 2
        assert tested["data"]["connection"]["ok"] is True

        await svc.handle_command(parse_command({"id": "list-1", "type": "provider.list", "payload": {}}))
        listed = _command_result(events, "provider.list")
        assert listed["ok"] is True
        provider = next(p for p in listed["data"]["providers"] if p["id"] == "nvidia")
        assert provider["active"] is True
        assert provider["configured"] is True
        assert provider["connected"] is True
        assert provider["base_url"] == base_url
        assert provider["active_model"] == MODEL_A
        assert provider["masked_api_key"].startswith("nvapi-")
        assert provider["enabled_model_count"] == 2
        assert RAW_KEY not in json.dumps(listed, default=str)

        await svc.handle_command(parse_command({"id": "config-1", "type": "get_config", "payload": {}}))
        current = _command_result(events, "get_config")
        assert current["ok"] is True
        assert current["data"]["active_provider"] == "nvidia"
        assert current["data"]["active_model"] == MODEL_A
        assert current["data"]["base_url"] == base_url
        assert current["data"]["masked_api_key"].startswith("nvapi-")
        assert RAW_KEY not in json.dumps(current, default=str)

        provider_requests = [r for r in _ProviderHandler.requests if r[1].startswith("/v1/")]
        assert ("GET", "/v1/models", f"Bearer {RAW_KEY}") in provider_requests
        # saveKey's chat probe is the only POST left: testConnection is a
        # lightweight GET /models check.
        assert len([r for r in provider_requests if r[0] == "POST"]) == 1
        assert len([r for r in provider_requests if r[0] == "GET"]) >= 2
    finally:
        for task in list(svc._metadata_refresh_tasks):
            if not task.done():
                task.cancel()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.asyncio
async def test_provider_save_invalid_key_reports_error_without_activating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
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
    monkeypatch.setattr(
        "config.provider_catalog.PROVIDER_CATALOG",
        {"nvidia": dict(PROVIDER_CATALOG["nvidia"])},
    )

    async def no_metadata_refresh() -> dict:
        return {}

    monkeypatch.setattr("config.provider_models.refresh_metadata_cache", no_metadata_refresh)
    _ProviderHandler.requests = []
    _ProviderHandler.delay = 0.0
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ProviderHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"

    events: list[BridgeEvent] = []

    async def emit(event: BridgeEvent) -> None:
        events.append(event)

    config = Config(cwd=tmp_path)
    config.model_name = "old/model"
    svc = KrythService(config, emit=emit)
    try:
        await svc.handle_command(
            parse_command(
                {
                    "id": "save-2",
                    "type": "provider.saveKey",
                    "payload": {
                        "providerId": "nvidia",
                        "apiKey": "wrong-key",
                        "baseUrl": base_url,
                        "protocol": "openai-compat",
                        "model": MODEL_A,
                    },
                }
            )
        )
        saved = _command_result(events, "provider.saveKey")
        assert saved["ok"] is False
        assert saved["data"]["statusCode"] == 401
        assert saved["data"]["error"] == "401 Invalid API Key"
        assert config.model_name == "old/model"
        assert config.providers.active_name != "nvidia"
        assert "wrong-key" not in json.dumps(saved, default=str)
    finally:
        for task in list(svc._metadata_refresh_tasks):
            if not task.done():
                task.cancel()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
