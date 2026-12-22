from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from config.loader import get_data_dir


class ProviderModelStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (get_data_dir() / "provider_models.sqlite")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _initialize(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS providers (
                    provider_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    protocol TEXT NOT NULL,
                    base_url TEXT NOT NULL,
                    is_custom INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    auto_enable_new INTEGER NOT NULL DEFAULT 1,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS provider_models (
                    provider_id TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    context_limit INTEGER,
                    output_limit INTEGER,
                    modalities TEXT NOT NULL DEFAULT '["text"]',
                    supports_tools INTEGER NOT NULL DEFAULT 0,
                    is_free INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    custom INTEGER NOT NULL DEFAULT 0,
                    source TEXT NOT NULL DEFAULT 'fallback',
                    updated_at REAL NOT NULL,
                    PRIMARY KEY(provider_id, model_id)
                );
                CREATE TABLE IF NOT EXISTS metadata_cache (
                    cache_key TEXT PRIMARY KEY,
                    data TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS provider_connection (
                    provider_id TEXT PRIMARY KEY,
                    ok INTEGER NOT NULL,
                    error TEXT,
                    latency_ms INTEGER NOT NULL DEFAULT 0,
                    model_count INTEGER,
                    tested_at REAL NOT NULL
                );
                """
            )

    def save_provider(self, provider_id: str, name: str, protocol: str, base_url: str, *, is_custom: bool = False) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO providers(provider_id, name, protocol, base_url, is_custom, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider_id) DO UPDATE SET
                    name=excluded.name, protocol=excluded.protocol, base_url=excluded.base_url,
                    is_custom=excluded.is_custom, updated_at=excluded.updated_at
                """,
                (provider_id, name, protocol, base_url, int(is_custom), time.time()),
            )

    def set_provider_enabled(self, provider_id: str, enabled: bool) -> None:
        # Upsert so toggles persist even before the provider row exists yet.
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO providers(provider_id, name, protocol, base_url, enabled, auto_enable_new, updated_at)
                VALUES (?, ?, 'openai-compat', '', ?, 1, ?)
                ON CONFLICT(provider_id) DO UPDATE SET
                    enabled=excluded.enabled, updated_at=excluded.updated_at
                """,
                (provider_id, provider_id, int(enabled), time.time()),
            )

    def set_auto_enable_new(self, provider_id: str, enabled: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO providers(provider_id, name, protocol, base_url, enabled, auto_enable_new, updated_at)
                VALUES (?, ?, 'openai-compat', '', 1, ?, ?)
                ON CONFLICT(provider_id) DO UPDATE SET
                    auto_enable_new=excluded.auto_enable_new, updated_at=excluded.updated_at
                """,
                (provider_id, provider_id, int(enabled), time.time()),
            )

    def provider_setting(self, provider_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT enabled, auto_enable_new FROM providers WHERE provider_id=?",
                (provider_id,),
            ).fetchone()
        return {
            "enabled": bool(row["enabled"]) if row else True,
            "auto_enable_new": bool(row["auto_enable_new"]) if row else True,
        }

    def set_connection_status(
        self,
        provider_id: str,
        ok: bool,
        *,
        error: str | None = None,
        latency_ms: int = 0,
        model_count: int | None = None,
    ) -> dict[str, Any]:
        """Persist the result of the most recent real connection check."""
        tested_at = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO provider_connection(provider_id, ok, error, latency_ms, model_count, tested_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider_id) DO UPDATE SET
                    ok=excluded.ok, error=excluded.error, latency_ms=excluded.latency_ms,
                    model_count=excluded.model_count, tested_at=excluded.tested_at
                """,
                (provider_id, int(ok), error, int(latency_ms), model_count, tested_at),
            )
        return {
            "ok": bool(ok),
            "error": error,
            "latencyMs": int(latency_ms),
            "modelCount": model_count,
            "testedAt": tested_at,
        }

    def connection_status(self, provider_id: str) -> dict[str, Any] | None:
        """Return the last real connection check, or None when never tested."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT ok, error, latency_ms, model_count, tested_at FROM provider_connection WHERE provider_id=?",
                (provider_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "ok": bool(row["ok"]),
            "error": row["error"],
            "latencyMs": int(row["latency_ms"]),
            "modelCount": row["model_count"],
            "testedAt": float(row["tested_at"]),
        }

    def list_custom_providers(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT provider_id, name, protocol, base_url, enabled, auto_enable_new
                FROM providers
                WHERE is_custom=1
                ORDER BY name COLLATE NOCASE
                """
            ).fetchall()
        return [
            {
                "id": row["provider_id"],
                "name": row["name"],
                "protocol": row["protocol"],
                "base_url": row["base_url"],
                "enabled": bool(row["enabled"]),
                "auto_enable_new": bool(row["auto_enable_new"]),
                "is_custom": True,
            }
            for row in rows
        ]

    def set_model_enabled(self, provider_id: str, model_id: str, enabled: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE provider_models SET enabled=? WHERE provider_id=? AND model_id=?",
                (int(enabled), provider_id, model_id),
            )

    def add_custom_model(
        self,
        provider_id: str,
        model_id: str,
        name: str,
        *,
        context_limit: int | None = None,
        supports_tools: bool = False,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO provider_models(
                    provider_id, model_id, name, context_limit, modalities,
                    supports_tools, enabled, custom, source, updated_at
                ) VALUES (?, ?, ?, ?, '["text"]', ?, 1, 1, 'custom', ?)
                ON CONFLICT(provider_id, model_id) DO UPDATE SET
                    name=excluded.name, context_limit=excluded.context_limit,
                    supports_tools=excluded.supports_tools, custom=1, source='custom',
                    enabled=provider_models.enabled, updated_at=excluded.updated_at
                """,
                (provider_id, model_id, name or model_id, context_limit, int(supports_tools), time.time()),
            )

    def remove_custom_model(self, provider_id: str, model_id: str) -> bool:
        """Delete a user-added custom model. Built-in models are only toggled."""
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM provider_models WHERE provider_id=? AND model_id=? AND custom=1",
                (provider_id, model_id),
            )
            return cursor.rowcount > 0

    def merge_models(self, provider_id: str, models: list[dict[str, Any]], *, source: str) -> list[dict[str, Any]]:
        setting = self.provider_setting(provider_id)
        existing = self.list_models(provider_id)
        existing_by_id = {str(item["model_id"]): item for item in existing}
        custom_by_id = {str(item["model_id"]): item for item in existing if item.get("custom")}
        for model in models:
            model_id = str(model["model_id"])
            prior = existing_by_id.get(model_id)
            custom = custom_by_id.get(model_id)
            if custom:
                continue
            enabled = bool(prior["enabled"]) if prior is not None and "enabled" in prior else setting["auto_enable_new"]
            values = (
                provider_id,
                model_id,
                str(model.get("name") or model_id),
                model.get("context_limit"),
                model.get("output_limit"),
                json.dumps(model.get("modalities") or ["text"]),
                int(bool(model.get("supports_tools"))),
                int(bool(model.get("is_free"))),
                int(enabled),
                int(bool(model.get("custom"))),
                source,
                time.time(),
            )
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO provider_models(
                        provider_id, model_id, name, context_limit, output_limit,
                        modalities, supports_tools, is_free, enabled, custom, source, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(provider_id, model_id) DO UPDATE SET
                        name=excluded.name, context_limit=excluded.context_limit,
                        output_limit=excluded.output_limit, modalities=excluded.modalities,
                        supports_tools=excluded.supports_tools, is_free=excluded.is_free,
                        custom=provider_models.custom,
                        source=excluded.source, updated_at=excluded.updated_at
                    """,
                    values,
                )
        return self.list_models(provider_id)

    def list_models(self, provider_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT model_id, name, context_limit, output_limit, modalities,
                       supports_tools, is_free, enabled, custom, source
                FROM provider_models
                WHERE provider_id=?
                ORDER BY enabled DESC, name COLLATE NOCASE
                """,
                (provider_id,),
            ).fetchall()
        return [
            {
                "model_id": row["model_id"],
                "name": row["name"],
                "context_limit": row["context_limit"],
                "output_limit": row["output_limit"],
                "modalities": json.loads(row["modalities"]) if row["modalities"] else ["text"],
                "supports_tools": bool(row["supports_tools"]),
                "is_free": bool(row["is_free"]),
                "enabled": bool(row["enabled"]),
                "custom": bool(row["custom"]),
                "source": row["source"],
            }
            for row in rows
        ]
