from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import httpx

from config.loader import get_data_dir

MODELS_DEV_URL = "https://models.dev/api.json"


def _metadata_cache_path() -> Path:
    return get_data_dir() / "provider_metadata_cache.json"


def load_metadata_cache(*, refresh: bool = False) -> dict[str, Any]:
    path = _metadata_cache_path()
    if path.is_file() and not refresh:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


async def refresh_metadata_cache() -> dict[str, Any]:
    path = _metadata_cache_path()
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            response = await client.get(MODELS_DEV_URL)
            if response.status_code == 200:
                data = response.json()
                if isinstance(data, dict):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    temporary = path.with_suffix(".tmp")
                    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                    temporary.replace(path)
                    return data
    except Exception:
        pass
    return load_metadata_cache()


def _metadata_for_model(metadata: dict[str, Any], model_id: str) -> dict[str, Any]:
    direct = metadata.get(model_id)
    if isinstance(direct, dict):
        return direct
    for provider_data in metadata.values():
        if not isinstance(provider_data, dict):
            continue
        models = provider_data.get("models")
        if isinstance(models, dict):
            candidate = models.get(model_id)
            if isinstance(candidate, dict):
                return candidate
    return {}


def enrich_models(model_ids: list[str], metadata: dict[str, Any]) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    lowered_free_markers = ("free", ":free")
    for model_id in model_ids:
        model_id = str(model_id).strip()
        if not model_id:
            continue
        info = _metadata_for_model(metadata, model_id)
        modalities = info.get("modalities")
        if not isinstance(modalities, list):
            modalities = info.get("modalities")
        if not isinstance(modalities, list):
            modalities = ["text"]
        modalities = [str(item).lower() for item in modalities if str(item).lower() in {"text", "image", "pdf"}]
        if not modalities:
            modalities = ["text"]
        context_limit = info.get("context_limit") or info.get("limit", {}).get("context")
        output_limit = info.get("output_limit") or info.get("limit", {}).get("output")
        supports_tools = bool(info.get("tool_call") or info.get("supports_tools") or info.get("tools"))
        is_free = bool(info.get("is_free") or any(marker in model_id.lower() for marker in lowered_free_markers))
        enriched.append(
            {
                "model_id": model_id,
                "name": str(info.get("name") or model_id),
                "context_limit": int(context_limit) if isinstance(context_limit, int) else None,
                "output_limit": int(output_limit) if isinstance(output_limit, int) else None,
                "modalities": modalities,
                "supports_tools": supports_tools,
                "is_free": is_free,
            }
        )
    return enriched


async def discover_models(provider_id: str, protocol: str, base_url: str, api_key: str) -> tuple[list[str], bool]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if provider_id == "openrouter":
        headers["HTTP-Referer"] = "https://kryth.local"
        headers["X-Title"] = "KRYTH"

    base = base_url.rstrip("/")
    if provider_id == "google":
        url = f"{base}/models"
    elif provider_id == "ollama":
        url = "http://localhost:11434/api/tags"
    else:
        url = f"{base}/models"

    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            response = await client.get(url, headers=headers)
            if response.status_code != 200:
                return [], False
            data = response.json()
    except Exception:
        return [], False

    ids: list[str] = []
    if provider_id == "ollama" and isinstance(data, dict):
        for item in data.get("models", []) or []:
            if isinstance(item, dict) and item.get("name"):
                ids.append(str(item["name"]))
    elif isinstance(data, dict) and isinstance(data.get("models"), list):
        for item in data["models"]:
            if isinstance(item, dict):
                model_id = item.get("name") or item.get("id")
                if model_id:
                    ids.append(str(model_id).split("/")[-1] if provider_id == "google" else str(model_id))
    elif isinstance(data, dict) and isinstance(data.get("data"), list):
        for item in data["data"]:
            if isinstance(item, dict) and item.get("id"):
                ids.append(str(item["id"]))
    return ids, True
