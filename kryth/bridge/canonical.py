"""Canonical Skills/MCP records shared by the bridge API and the desktop UI.

One record shape for both kinds:

    { id, kind, source, slug, enabled, status, error, ...legacy fields }

`id` is always ``<kind>:<source>:<slug>`` so the backend and the frontend can
deduplicate and order records the same way.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

SKILL_KIND = "skill"
MCP_KIND = "mcp"

SKILL_SOURCES = ("workspace", "global", "builtin")
MCP_SOURCES = ("workspace", "global", "builtin")

MCP_STATUSES = ("disconnected", "connecting", "auth_required", "ready", "error")

_SKILL_SCOPE_TO_SOURCE = {
    "project": "workspace",
    "workspace": "workspace",
    "user": "global",
    "global": "global",
    "builtin": "builtin",
}
_SOURCE_RANK = {"workspace": 0, "global": 1, "builtin": 2}
_SLUG_RE = re.compile(r"[^a-z0-9._-]+")


def slugify(value: object) -> str:
    """Return a stable, lowercase slug for a skill name or MCP server name."""
    raw = str(value or "").strip().lower()
    slug = _SLUG_RE.sub("-", raw).strip("-")
    return slug or "unnamed"


def canonical_id(kind: str, source: str, slug: str) -> str:
    return f"{kind}:{source}:{slug}"


def normalize_skill_source(value: object) -> str:
    raw = str(value or "").strip().lower()
    return _SKILL_SCOPE_TO_SOURCE.get(raw, "workspace")


def normalize_mcp_source(value: object) -> str:
    raw = str(value or "").strip().lower()
    if raw in MCP_SOURCES:
        return raw
    return "global"


def normalize_mcp_status(raw_status: object, *, enabled: bool = True, auth_required: bool = False) -> str:
    """Map any legacy MCP status string onto the canonical five-state model."""
    raw = str(raw_status or "").strip().lower()
    if auth_required or raw in {"auth_required", "auth-required", "unauthorized"}:
        return "auth_required"
    if raw in {"connected", "ready", "ok"}:
        return "ready"
    if raw in {"connecting", "starting", "initializing"}:
        return "connecting"
    if raw in {"error", "failed", "failure", "crashed"} or "error" in raw:
        return "error"
    if not enabled:
        return "disconnected"
    if raw in {"", "disconnected", "stopped", "disabled", "idle", "sleeping"}:
        return "disconnected"
    return "disconnected"


def canonical_skill(record: Mapping[str, Any]) -> dict[str, Any]:
    """Return a canonical skill record, preserving every existing field."""
    item = dict(record)
    name = str(item.get("name") or item.get("slug") or "unnamed").strip() or "unnamed"
    source = normalize_skill_source(item.get("source") or item.get("scope"))
    slug = str(item.get("slug") or slugify(name))
    enabled = bool(item.get("enabled", True))
    error = item.get("error")
    status = "ready" if enabled else "disabled"
    if error:
        status = "error"
    item.update(
        {
            "id": canonical_id(SKILL_KIND, source, slug),
            "kind": SKILL_KIND,
            "source": source,
            "slug": slug,
            "name": name,
            "enabled": enabled,
            "status": status,
            "error": error,
        }
    )
    return item


def canonical_mcp(record: Mapping[str, Any]) -> dict[str, Any]:
    """Return a canonical MCP server record, preserving every existing field."""
    item = dict(record)
    name = str(item.get("name") or item.get("slug") or "unnamed").strip() or "unnamed"
    source = normalize_mcp_source(item.get("source"))
    slug = str(item.get("slug") or slugify(name))
    enabled = bool(item.get("enabled", True))
    error = item.get("error")
    if not error:
        error = item.get("last_error")
    raw_status = item.get("status")
    status = normalize_mcp_status(
        raw_status,
        enabled=enabled,
        auth_required=bool(item.get("auth_required", False)),
    )
    item.update(
        {
            "id": canonical_id(MCP_KIND, source, slug),
            "kind": MCP_KIND,
            "source": source,
            "slug": slug,
            "name": name,
            "enabled": enabled,
            "status": status,
            "error": error or None,
            "raw_status": raw_status,
            "connected": status == "ready",
        }
    )
    return item


def _sort_key(item: Mapping[str, Any]) -> tuple[int, str, str]:
    return (_SOURCE_RANK.get(str(item.get("source")), 9), str(item.get("kind")), str(item.get("id")))


def dedupe_canonical(
    records: Iterable[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deduplicate canonical records.

    Returns ``(records, conflicts)``. Exactly one record is kept per canonical
    id. Input order is preserved for the winner; the output is sorted by
    source rank and id so reloads produce a stable order. Two records with the
    same id but different meaningful fields are reported in ``conflicts``
    instead of being merged silently.
    """
    kept: dict[str, dict[str, Any]] = {}
    conflicts: list[dict[str, Any]] = []
    for record in records:
        item = dict(record)
        key = str(item.get("id") or "")
        if not key:
            continue
        existing = kept.get(key)
        if existing is None:
            kept[key] = item
            continue
        diff = [
            field
            for field in ("name", "description", "enabled", "status", "error", "source", "url", "command", "path")
            if field in existing or field in item
            if existing.get(field) != item.get(field)
        ]
        if diff:
            conflicts.append({"id": key, "fields": diff, "kept": existing, "dropped": item})
    ordered = sorted(kept.values(), key=_sort_key)
    return ordered, conflicts


def mutation_result(
    *,
    ok: bool,
    item: Mapping[str, Any] | None = None,
    error_code: str | None = None,
    message: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Standard mutation contract payload: ``{ok, item, errorCode, message}``."""
    payload: dict[str, Any] = {
        "ok": ok,
        "item": dict(item) if item is not None else None,
        "errorCode": error_code,
        "message": message,
    }
    payload.update(extra)
    return payload


def skill_stub(name: str, scope: str | None = None, *, enabled: bool = True, error: str | None = None) -> dict[str, Any]:
    return canonical_skill(
        {
            "name": name,
            "scope": scope or "project",
            "enabled": enabled,
            "error": error,
        }
    )


def mcp_stub(name: str, *, enabled: bool = True, status: str = "disconnected", error: str | None = None) -> dict[str, Any]:
    return canonical_mcp(
        {
            "name": name,
            "source": "global",
            "enabled": enabled,
            "status": status,
            "error": error,
        }
    )
