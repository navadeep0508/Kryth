"""Official MCP Registry client and local cache for KRYTH."""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


REGISTRY_BASE = "https://registry.modelcontextprotocol.io"
CACHE_TTL_SEC = 6 * 60 * 60


def cache_path() -> Path:
    root = Path.home() / ".kryth"
    root.mkdir(parents=True, exist_ok=True)
    return root / "mcp_registry_cache.json"


def _fetch_json(url: str, timeout: int = 20) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "KRYTH/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        data = response.read(5_000_000)
    return json.loads(data.decode("utf-8"))


def _normalize_icon(icon: dict[str, Any]) -> str | None:
    src = icon.get("src")
    if not isinstance(src, str):
        return None
    src = src.strip()
    if not src.startswith("https://"):
        return None
    return src


def _command_from_package(pkg: dict[str, Any]) -> tuple[str | None, list[str]]:
    registry_type = str(pkg.get("registryType") or "").lower()
    identifier = str(pkg.get("identifier") or "").strip()
    runtime_hint = str(pkg.get("runtimeHint") or "").strip().lower()
    if not identifier:
        return None, []
    if registry_type in {"npm", "pypi", "cargo", "nuget", "mcpb"}:
        if runtime_hint:
            command = runtime_hint
        elif registry_type == "npm":
            command = "npx"
        elif registry_type == "pypi":
            command = "uvx"
        else:
            command = None
        args: list[str] = []
        if command == "npx" and "-y" not in (pkg.get("runtimeArguments") or []):
            args.append("-y")
        args.append(identifier)
        # Append declared positional/named package arguments as simple values.
        for arg in pkg.get("packageArguments") or []:
            if isinstance(arg, dict):
                value = arg.get("value")
                if isinstance(value, str) and value:
                    args.append(value)
        return command, args
    if registry_type == "oci":
        return "docker", ["run", "--rm", "-i", identifier]
    return None, []


def _normalize_server(raw: dict[str, Any]) -> dict[str, Any] | None:
    server = raw.get("server") if isinstance(raw.get("server"), dict) else raw
    if not isinstance(server, dict):
        return None
    name = str(server.get("name") or "").strip()
    description = str(server.get("description") or "").strip()
    if not name or not description:
        return None
    title = str(server.get("title") or "").strip() or name.split("/")[-1].replace("-", " ").title()
    version = str(server.get("version") or "").strip()
    icons = []
    for icon in server.get("icons") or []:
        if isinstance(icon, dict):
            src = _normalize_icon(icon)
            if src:
                icons.append({"src": src, "mimeType": icon.get("mimeType"), "theme": icon.get("theme")})
    packages = server.get("packages") or []
    first_package = packages[0] if packages and isinstance(packages[0], dict) else {}
    command, args = _command_from_package(first_package)
    remotes = server.get("remotes") or []
    remote = remotes[0] if remotes and isinstance(remotes[0], dict) else {}
    url = remote.get("url") if isinstance(remote, dict) else None
    transport = "stdio"
    if url:
        transport = str(remote.get("type") or "http")
    elif first_package.get("transport"):
        transport = str((first_package.get("transport") or {}).get("type") or "stdio")
    env_vars = []
    for item in first_package.get("environmentVariables") or []:
        if isinstance(item, dict) and item.get("name"):
            env_vars.append({
                "name": item["name"],
                "description": item.get("description"),
                "required": bool(item.get("isRequired")),
                "secret": bool(item.get("isSecret")),
            })
    repository = server.get("repository") if isinstance(server.get("repository"), dict) else {}
    publisher = name.split("/")[0] if "/" in name else name
    meta = raw.get("_meta") if isinstance(raw.get("_meta"), dict) else {}
    official_meta = meta.get("io.modelcontextprotocol.registry/official") if isinstance(meta.get("io.modelcontextprotocol.registry/official"), dict) else {}
    namespace = name.split("/")[0]
    category = "Other"
    lowered = f"{name} {description} {title}".lower()
    if any(k in lowered for k in ("browser", "playwright", "chrome", "puppeteer", "fetch", "search", "firecrawl")):
        category = "Browser & Web"
    elif any(k in lowered for k in ("github", "gitlab", "linear", "jira", "sentry", "docker", "kubernetes", "terraform", "vercel")):
        category = "Development"
    elif any(k in lowered for k in ("postgres", "sqlite", "mysql", "redis", "database", "supabase", "mongo")):
        category = "Databases"
    elif any(k in lowered for k in ("slack", "notion", "drive", "calendar", "gmail", "docs", "sheets")):
        category = "Productivity"
    elif any(k in lowered for k in ("figma", "image", "media", "blender")):
        category = "Design & Media"
    elif any(k in lowered for k in ("stripe", "hubspot", "salesforce", "analytics", "posthog")):
        category = "Payments & Analytics"
    elif any(k in lowered for k in ("memory", "knowledge", "vector", "embedding", "llama", "langchain")):
        category = "AI & Knowledge"
    return {
        "id": name,
        "name": title,
        "canonicalName": name,
        "description": description,
        "publisher": publisher,
        "publisherType": "official" if namespace.startswith("io.modelcontextprotocol") or namespace.startswith("io.github") else "community",
        "category": category,
        "version": version,
        "icons": icons,
        "logo": icons[0]["src"] if icons else None,
        "websiteUrl": server.get("websiteUrl"),
        "repositoryUrl": repository.get("url") if isinstance(repository, dict) else None,
        "transport": transport,
        "command": command,
        "args": args,
        "url": url,
        "environmentVariables": env_vars,
        "packages": packages,
        "remotes": remotes,
        "status": official_meta.get("status", "active"),
        "isLatest": bool(official_meta.get("isLatest", True)),
        "updatedAt": official_meta.get("updatedAt"),
        "verified": namespace.startswith("io.modelcontextprotocol") or namespace.startswith("io.github"),
    }


def fetch_catalog(query: str = "", limit: int = 50, cursor: str | None = None, refresh: bool = False) -> dict[str, Any]:
    cache_file = cache_path()
    cached: dict[str, Any] | None = None
    if cache_file.exists() and not refresh:
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            cached = None
    if cached and time.time() - float(cached.get("fetchedAt", 0)) < CACHE_TTL_SEC and not query and not cursor:
        items = cached.get("items", [])
    else:
        items = None

    error = None
    next_cursor = cursor
    if items is None:
        try:
            params = {"limit": str(min(max(limit, 1), 100)), "version": "latest"}
            if cursor:
                params["cursor"] = cursor
            if query:
                params["search"] = query
            url = REGISTRY_BASE + "/v0.1/servers?" + urllib.parse.urlencode(params)
            data = _fetch_json(url)
            raw_servers = data.get("servers") if isinstance(data, dict) else None
            if not isinstance(raw_servers, list):
                raw_servers = []
            items = []
            seen: set[str] = set()
            for raw in raw_servers:
                normalized = _normalize_server(raw if isinstance(raw, dict) else {})
                if not normalized:
                    continue
                if normalized["id"] in seen:
                    continue
                seen.add(normalized["id"])
                items.append(normalized)
            meta = data.get("metadata") if isinstance(data, dict) else {}
            next_cursor = meta.get("nextCursor") if isinstance(meta, dict) else None
            cache_file.write_text(json.dumps({"fetchedAt": time.time(), "items": items, "nextCursor": next_cursor}, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            error = str(exc)
            if cached:
                items = cached.get("items", [])
                next_cursor = cached.get("nextCursor")
            else:
                items = []

    # Local filtering when a cached full page is used.
    if query:
        q = query.lower()
        items = [item for item in items if q in " ".join(str(item.get(k, "")) for k in ("name", "description", "publisher", "category", "canonicalName")).lower()]
    return {
        "servers": items[:limit],
        "nextCursor": next_cursor,
        "count": len(items),
        "fetchedAt": time.time(),
        "error": error,
        "source": REGISTRY_BASE,
    }
