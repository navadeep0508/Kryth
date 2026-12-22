"""Provider configuration tests for KRYTH Design Intelligence 1.0.

Covers: missing keys, invalid endpoints, provider persistence across restarts,
provider removal, and connection-test input validation. These tests exercise
the backend provider layer without requiring a live LLM provider (network
access is intentionally avoided).
"""

from __future__ import annotations

from pathlib import Path

import pytest

import config.keyring_store as keyring_store
import config.loader as loader
from config.config import Config
from config.setup_wizard import SetupWizard


def test_missing_provider_means_empty_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """With no stored credentials and no env key, the provider registry is empty."""
    credentials_path = tmp_path / "credentials.toml"
    config_path = tmp_path / "config.toml"
    monkeypatch.setattr(keyring_store, "KEYRING_AVAILABLE", False)
    monkeypatch.setattr(keyring_store, "_kryth_path", lambda: credentials_path)
    monkeypatch.setattr(keyring_store, "_legacy_path", lambda: credentials_path)
    monkeypatch.setattr(loader, "get_system_config_path", lambda: config_path)
    monkeypatch.setattr(loader, "_get_project_config", lambda _cwd: None)

    cfg = Config(cwd=tmp_path)
    assert cfg.providers.active_name == ""
    assert cfg.providers.list_names() == []
    assert cfg.api_key is None
    assert cfg.base_url is None
    assert SetupWizard(cfg).is_first_launch()


def test_set_provider_stores_empty_base_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """save_setup stores what it is given; base_url validation happens at the
    bridge layer (_handle_set_provider), not in save_setup itself."""
    credentials_path = tmp_path / "credentials.toml"
    config_path = tmp_path / "config.toml"
    monkeypatch.setattr(keyring_store, "KEYRING_AVAILABLE", False)
    monkeypatch.setattr(keyring_store, "_kryth_path", lambda: credentials_path)
    monkeypatch.setattr(keyring_store, "_legacy_path", lambda: credentials_path)
    monkeypatch.setattr(loader, "get_system_config_path", lambda: config_path)
    monkeypatch.setattr(loader, "_get_project_config", lambda _cwd: None)

    cfg = Config(cwd=tmp_path)
    wizard = SetupWizard(cfg)
    # save_setup does not validate base_url; it stores the profile as given.
    wizard.save_setup(
        provider="openai",
        base_url="",
        api_key="sk-test",
        model="gpt-4o",
    )
    assert cfg.providers.active_name == "openai"
    assert cfg.providers.get("openai").base_url == ""
    assert cfg.providers.get("openai").api_key == "sk-test"


def test_persistence_across_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Provider config persists across Config reload via keyring/TOML."""
    credentials_path = tmp_path / "credentials.toml"
    config_path = tmp_path / "config.toml"
    monkeypatch.setattr(keyring_store, "KEYRING_AVAILABLE", False)
    monkeypatch.setattr(keyring_store, "_kryth_path", lambda: credentials_path)
    monkeypatch.setattr(keyring_store, "_legacy_path", lambda: credentials_path)
    monkeypatch.setattr(loader, "get_system_config_path", lambda: config_path)
    monkeypatch.setattr(loader, "_get_project_config", lambda _cwd: None)

    setup_config = Config(cwd=tmp_path)
    SetupWizard(setup_config).save_setup(
        provider="groq",
        base_url="https://api.groq.com/openai/v1",
        api_key="gsk_test123456789",
        model="llama-3.3-70b-versatile",
    )

    restarted = loader.load_config(cwd=tmp_path)
    assert restarted.providers.active_name == "groq"
    assert restarted.model.name == "llama-3.3-70b-versatile"
    assert restarted.api_key == "gsk_test123456789"
    assert restarted.base_url == "https://api.groq.com/openai/v1"
    assert not SetupWizard(restarted).is_first_launch()


def test_remove_provider_clears_credentials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Removing a provider clears its stored credentials and deactivates it."""
    credentials_path = tmp_path / "credentials.toml"
    config_path = tmp_path / "config.toml"
    monkeypatch.setattr(keyring_store, "KEYRING_AVAILABLE", False)
    monkeypatch.setattr(keyring_store, "_kryth_path", lambda: credentials_path)
    monkeypatch.setattr(keyring_store, "_legacy_path", lambda: credentials_path)
    monkeypatch.setattr(loader, "get_system_config_path", lambda: config_path)
    monkeypatch.setattr(loader, "_get_project_config", lambda _cwd: None)

    setup_config = Config(cwd=tmp_path)
    SetupWizard(setup_config).save_setup(
        provider="deepseek",
        base_url="https://api.deepseek.com/v1",
        api_key="sk-dummy",
        model="deepseek-chat",
    )

    # In-memory config reflects the save immediately.
    assert setup_config.providers.active_name == "deepseek"

    # Remove via the registry (mirrors the bridge remove_provider handler).
    from config.keyring_store import clear_credential

    clear_credential("deepseek", "api_key")
    clear_credential("deepseek", "base_url")
    clear_credential("deepseek", "model")
    # The bridge also clears the active-profile marker when removing the active
    # provider, so load_config() does not resurrect an empty shell.
    clear_credential("_kryth", "active_provider")
    removed = setup_config.providers.remove("deepseek")
    assert removed is True
    assert setup_config.providers.active_name == ""
    assert setup_config.providers.list_names() == []

    # Reload from disk should find no active provider.
    reloaded = loader.load_config(cwd=tmp_path)
    assert reloaded.providers.active_name == ""
    assert reloaded.api_key is None


def test_unknown_provider_removal_returns_false(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Removing an unknown provider returns False and does not error."""
    credentials_path = tmp_path / "credentials.toml"
    config_path = tmp_path / "config.toml"
    monkeypatch.setattr(keyring_store, "KEYRING_AVAILABLE", False)
    monkeypatch.setattr(keyring_store, "_kryth_path", lambda: credentials_path)
    monkeypatch.setattr(keyring_store, "_legacy_path", lambda: credentials_path)
    monkeypatch.setattr(loader, "get_system_config_path", lambda: config_path)
    monkeypatch.setattr(loader, "_get_project_config", lambda _cwd: None)

    cfg = Config(cwd=tmp_path)
    assert cfg.providers.remove("does-not-exist") is False


def test_provider_defaults_known_providers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Provider defaults are available for the known provider set."""
    credentials_path = tmp_path / "credentials.toml"
    config_path = tmp_path / "config.toml"
    monkeypatch.setattr(keyring_store, "KEYRING_AVAILABLE", False)
    monkeypatch.setattr(keyring_store, "_kryth_path", lambda: credentials_path)
    monkeypatch.setattr(keyring_store, "_legacy_path", lambda: credentials_path)
    monkeypatch.setattr(loader, "get_system_config_path", lambda: config_path)
    monkeypatch.setattr(loader, "_get_project_config", lambda _cwd: None)

    cfg = Config(cwd=tmp_path)
    wizard = SetupWizard(cfg)

    for key in ("openrouter", "openai", "anthropic", "google", "groq", "ollama"):
        defaults = wizard.select_provider_defaults(key)
        assert "type" in defaults
        assert "base_url" in defaults


def test_predefined_catalog_has_requested_provider_fields() -> None:
    from config.provider_catalog import PROVIDER_CATALOG

    assert PROVIDER_CATALOG["nvidia"]["base_url"] == "https://integrate.api.nvidia.com/v1"
    assert PROVIDER_CATALOG["google"]["protocol"] == "gemini"
    assert PROVIDER_CATALOG["ollama"]["is_local"] is True
    assert PROVIDER_CATALOG["lmstudio"]["base_url"] == "http://localhost:1234/v1"


def test_provider_store_preserves_toggles_and_custom_models(tmp_path: Path) -> None:
    from config.provider_store import ProviderModelStore

    store = ProviderModelStore(tmp_path / "provider.sqlite")
    store.save_provider("groq", "Groq", "openai-compat", "https://api.groq.com/openai/v1")
    merged = store.merge_models(
        "groq",
        [{"model_id": "live-a", "name": "Live A", "modalities": ["text"], "supports_tools": True}],
        source="live",
    )
    assert merged[0]["enabled"] is True
    store.set_model_enabled("groq", "live-a", False)
    store.add_custom_model("groq", "custom-a", "Custom A", context_limit=128000, supports_tools=True)
    refreshed = store.merge_models(
        "groq",
        [{"model_id": "live-a", "name": "Live A", "modalities": ["text"], "supports_tools": True}],
        source="fallback",
    )
    by_id = {model["model_id"]: model for model in refreshed}
    assert by_id["live-a"]["enabled"] is False
    assert by_id["custom-a"]["custom"] is True
    assert by_id["custom-a"]["context_limit"] == 128000


def test_flex_model_merge_falls_back_to_defaults(tmp_path: Path) -> None:
    from config.provider_models import enrich_models

    enriched = enrich_models(["offline-a", "offline-b"], {})
    assert [item["model_id"] for item in enriched] == ["offline-a", "offline-b"]
