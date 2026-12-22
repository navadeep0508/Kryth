"""Lazy, memory-bounded MCP server pool and cached catalog manager for KRYTH."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path
import time
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from config.config import Config, MCPServerConfig
from config.loader import get_data_dir
from tools.mcp.auth import MCPAuthRequiredError, MCPOAuthManager
from tools.mcp.client import MCPClient, MCPServerStatus, MCPToolInfo
from tools.mcp.mcp_tool import MCPTool

if TYPE_CHECKING:
    from tools.registry import ToolRegistry

logger = logging.getLogger(__name__)


def _server_signature(cfg: MCPServerConfig) -> str:
    payload = cfg.model_dump(mode="json", exclude={"enabled", "eager", "idle_timeout_sec"})
    if payload.get("cwd") is not None:
        payload["cwd"] = str(payload["cwd"])
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:16]


class MCPManager:
    """Manages on-demand MCP connections, disk tool catalog cache, and LRU eviction."""

    def __init__(
        self,
        config: Config,
        *,
        cache_dir: Path | None = None,
        auth_manager: MCPOAuthManager | None = None,
    ) -> None:
        self.config = config
        self._clients: dict[str, MCPClient] = {}
        self._catalog: dict[str, list[MCPToolInfo]] = {}
        self._catalog_sigs: dict[str, str] = {}
        self._cache_path = (cache_dir or get_data_dir()) / "mcp_catalog_cache.json"
        self._attached_registry: "ToolRegistry | None" = None
        self._user_input_requester: Callable[..., Awaitable[dict[str, Any]]] | None = None
        self.auth_manager = auth_manager or MCPOAuthManager()
        self._initialized = False

    def set_user_input_requester(
        self,
        requester: Callable[..., Awaitable[dict[str, Any]]] | None,
    ) -> None:
        """Bind async user-input suspension callback to MCP clients for `elicitation/create`."""
        self._user_input_requester = requester
        for client in self._clients.values():
            if hasattr(client, "set_user_input_requester"):
                client.set_user_input_requester(requester)

    @property
    def clients(self) -> list[MCPClient]:
        return list(self._clients.values())

    def get_client(self, name: str) -> MCPClient | None:
        return self._clients.get(name)

    def _load_catalog_cache(self) -> None:
        if not self._cache_path.is_file():
            return
        try:
            raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(raw, dict):
            return
        for server_name, entry in raw.items():
            if not isinstance(entry, dict):
                continue
            cfg = self.config.mcp_servers.get(server_name)
            if cfg is not None and entry.get("sig") != _server_signature(cfg):
                continue
            tools = [
                MCPToolInfo.from_dict({**t, "server_name": server_name})
                for t in entry.get("tools", [])
                if isinstance(t, dict) and t.get("name")
            ]
            self._catalog[server_name] = tools
            if isinstance(entry.get("sig"), str):
                self._catalog_sigs[server_name] = entry["sig"]

    def _save_catalog_cache(self) -> None:
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            data: dict[str, Any] = {}
            for server_name, tools in self._catalog.items():
                cfg = self.config.mcp_servers.get(server_name)
                sig = _server_signature(cfg) if cfg is not None else self._catalog_sigs.get(server_name, "")
                data[server_name] = {
                    "sig": sig,
                    "tools": [t.to_dict() for t in tools],
                }
            tmp = self._cache_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self._cache_path)
        except OSError as exc:
            logger.debug("Could not persist MCP catalog cache: %s", exc)

    async def _enforce_process_cap(
        self,
        exclude_server: str | None = None,
        registry: "ToolRegistry | None" = None,
    ) -> None:
        """Keep at most `max_active_mcp_servers` live stdio servers (8 GB RAM protection).

        The cap counts every connected stdio server, including ones with an
        in-flight call: those are busy, not free capacity. Servers with an
        in-flight call are only skipped as eviction *victims* so a running
        tool call is never cut off underneath the agent.
        """
        cap = max(1, int(getattr(self.config, "max_active_mcp_servers", 3)))
        connected_stdio = [
            client
            for name, client in self._clients.items()
            if name != exclude_server
            and client.status == MCPServerStatus.CONNECTED
            and client.config.command
        ]
        if len(connected_stdio) < cap:
            return
        connected_stdio.sort(key=lambda c: c.last_used_at)
        target_registry = registry or getattr(self, "_attached_registry", None)
        while len(connected_stdio) >= cap and connected_stdio:
            # Never evict a server that is running a tool call right now.
            victim = next((c for c in connected_stdio if not c._in_flight_actions), None)
            if victim is None:
                logger.warning(
                    "Active MCP server cap (%d) exceeded, but every live stdio "
                    "server is busy; leaving them running.",
                    cap,
                )
                return
            connected_stdio.remove(victim)
            logger.info("Evicting idle MCP server '%s' to respect active server cap (%d)", victim.name, cap)
            await self.disconnect_server(victim.name)
            if target_registry is not None and hasattr(target_registry, "deactivate_mcp_server"):
                target_registry.deactivate_mcp_server(victim.name)

    async def evict_idle(self, registry: "ToolRegistry | None" = None) -> list[str]:
        """Disconnect any connected MCP servers past their idle timeout."""
        now = time.monotonic()
        evicted: list[str] = []
        for name, client in list(self._clients.items()):
            timeout_sec = getattr(client.config, "idle_timeout_sec", 300)
            if timeout_sec <= 0 or client.status != MCPServerStatus.CONNECTED:
                continue
            if client._in_flight_actions:
                continue
            if (now - client.last_used_at) >= timeout_sec:
                await self.disconnect_server(name)
                if registry is not None and hasattr(registry, "deactivate_mcp_server"):
                    registry.deactivate_mcp_server(name)
                evicted.append(name)
        return evicted

    async def connect_server(
        self,
        name: str,
        server_config: MCPServerConfig,
        registry: "ToolRegistry | None" = None,
    ) -> MCPClient:
        """Connect (or reuse/reconnect) a single named MCP server on demand."""
        if registry is not None:
            self._attached_registry = registry
        existing = self._clients.get(name)
        if existing is not None:
            if existing.status == MCPServerStatus.CONNECTED and (
                existing._session is not None or existing._client is not None
            ):
                existing.last_used_at = time.monotonic()
                return existing
            try:
                await existing.disconnect()
            except Exception:
                pass

        if server_config.command:
            await self._enforce_process_cap(exclude_server=name, registry=registry)

        client = MCPClient(
            name=name,
            config=server_config,
            cwd=self.config.cwd,
            user_input_requester=self._user_input_requester,
            auth_manager=self.auth_manager,
        )
        self._clients[name] = client
        try:
            await asyncio.wait_for(client.connect(), timeout=server_config.startup_timeout)
        except asyncio.TimeoutError as exc:
            # A bare TimeoutError has an empty message, so the agent would
            # only learn that "something" failed. Say what timed out.
            timeout = server_config.startup_timeout
            client.status = MCPServerStatus.ERROR
            client.last_error = f"Timed out after {timeout:g}s while connecting."
            raise RuntimeError(
                f"Failed to connect to MCP server '{name}': timed out after {timeout:g}s."
            ) from exc
        if client.status == MCPServerStatus.CONNECTED:
            self._catalog[name] = list(client.tools)
            self._catalog_sigs[name] = _server_signature(server_config)
            self._save_catalog_cache()
        return client

    async def disconnect_server(self, name: str) -> None:
        """Disconnect and remove a single named MCP server."""
        client = self._clients.pop(name, None)
        if client is not None:
            await client.disconnect()

    @staticmethod
    def _tool_summary(tool_info: MCPToolInfo) -> dict[str, Any]:
        if tool_info.destructive_hint is True:
            mutating = True
        elif tool_info.read_only_hint is True:
            mutating = False
        elif tool_info.read_only_hint is False:
            mutating = True
        else:
            lowered = tool_info.name.lower()
            mutating = not lowered.startswith(("get_", "list_", "read_", "search_", "find_", "inspect_", "fetch_"))
        return {
            "name": tool_info.name,
            "description": tool_info.description,
            "read_only_hint": tool_info.read_only_hint,
            "destructive_hint": tool_info.destructive_hint,
            "idempotent_hint": tool_info.idempotent_hint,
            "mutating": mutating,
        }

    def active_stdio_count(self) -> int:
        return sum(
            1
            for client in self._clients.values()
            if client.status == MCPServerStatus.CONNECTED and client.config.command
        )

    def resolve_server_name(self, name: str) -> str | None:
        """Resolve a user-supplied server name to a configured canonical key.

        Configured server keys are the single identity used by search, list and
        activation. Exact matches win; a case-insensitive match is accepted so
        `mcp_activate(server="Figma")` resolves the configured `figma` entry.
        Built-in/live-only clients are never returned as configured servers.
        """
        raw = str(name or "").strip()
        if not raw:
            return None
        if raw in self.config.mcp_servers:
            return raw
        lowered = raw.lower()
        for key in self.config.mcp_servers:
            if key.lower() == lowered:
                return key
        return None

    def get_catalog_summary(self) -> list[dict[str, Any]]:
        """Return lightweight metadata & live runtime telemetry without spawning idle servers."""
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        mono_now = time.monotonic()
        wall_now = time.time()

        for name, cfg in self.config.mcp_servers.items():
            seen.add(name)
            client = self._clients.get(name)
            connected = bool(client is not None and client.status == MCPServerStatus.CONNECTED)
            tools = list(client.tools) if connected else self._catalog.get(name, [])
            idle_timeout = int(getattr(cfg, "idle_timeout_sec", 300))
            last_used_at: float | None = None
            idle_remaining: int | None = None
            if connected and client is not None:
                elapsed = max(0.0, mono_now - client.last_used_at)
                last_used_at = round(wall_now - elapsed, 3)
                if idle_timeout > 0:
                    idle_remaining = max(0, int(round(idle_timeout - elapsed)))
            tool_summaries = [self._tool_summary(t) for t in tools]
            token_status = self.auth_manager.token_store.public_status(name)
            has_header_auth = any(
                str(k).lower() == "authorization" and str(v).strip()
                for k, v in (getattr(cfg, "headers", None) or {}).items()
            )
            auth_required = bool(client and getattr(client, "auth_required", False))
            authenticated = (
                bool(client.authenticated)
                if client is not None and connected
                else bool(token_status["authenticated"] or has_header_auth)
            )
            if auth_required:
                authenticated = False
            items.append(
                {
                    "name": name,
                    "configured": True,
                    "activatable": True,
                    "builtin": False,
                    "enabled": bool(cfg.enabled),
                    "eager": bool(getattr(cfg, "eager", False)),
                    "connected": connected,
                    "status": (
                        "auth_required"
                        if auth_required
                        else (client.status.value if client else ("disconnected" if cfg.enabled else "disabled"))
                    ),
                    "transport": cfg.transport if getattr(cfg, "transport", "auto") != "auto" else ("http" if cfg.url else "stdio"),
                    "url": cfg.url,
                    "tools": tool_summaries,
                    "discovered_tools": tool_summaries,
                    "cached": name in self._catalog,
                    "idle_timeout_sec": idle_timeout,
                    "last_used_at": last_used_at,
                    "idle_remaining_sec": idle_remaining,
                    "env_keys": sorted((cfg.env or {}).keys()),
                    "auth_required": auth_required,
                    "auth_type": (
                        getattr(client, "auth_type", None)
                        if client is not None
                        else token_status.get("auth_type")
                    ),
                    "authenticated": authenticated,
                    "last_error": client.last_error if client is not None else None,
                }
            )

        for name, client in self._clients.items():
            if name in seen:
                continue
            connected = client.status == MCPServerStatus.CONNECTED
            idle_timeout = int(getattr(client.config, "idle_timeout_sec", 300))
            elapsed = max(0.0, mono_now - client.last_used_at) if connected else 0.0
            tool_summaries = [self._tool_summary(t) for t in client.tools]
            items.append(
                {
                    "name": name,
                    "configured": False,
                    "activatable": False,
                    "builtin": name.lower() == "browser",
                    "enabled": True,
                    "eager": False,
                    "connected": connected,
                    "status": client.status.value,
                    "transport": "http" if client.config.url else "stdio",
                    "url": client.config.url,
                    "tools": tool_summaries,
                    "discovered_tools": tool_summaries,
                    "cached": True,
                    "idle_timeout_sec": idle_timeout,
                    "last_used_at": round(wall_now - elapsed, 3) if connected else None,
                    "idle_remaining_sec": max(0, int(round(idle_timeout - elapsed))) if connected and idle_timeout > 0 else None,
                    "env_keys": sorted((client.config.env or {}).keys()),
                }
            )
        return items

    # Words that carry no signal when matching a server/tool name.
    _SEARCH_STOPWORDS = frozenset(
        {
            "a", "an", "the", "and", "or", "of", "for", "to", "in", "on", "at",
            "with", "use", "using", "please", "me", "my", "i", "want", "need",
            "can", "you", "is", "are", "do", "does", "have", "has", "any",
            "some", "get", "find", "search", "show", "list", "all", "mcp",
            "server", "servers", "tool", "tools",
        }
    )

    @classmethod
    def _search_tokens(cls, query: str) -> list[str]:
        """Split a natural-language query into meaningful match tokens.

        An empty result means "no filter": the query carried no signal (it was
        empty, or made only of words like "show me all the tools"), so every
        configured server is a candidate.
        """
        raw = (query or "").lower().replace("_", " ").replace("-", " ")
        tokens = [t for t in raw.split() if t]
        return [t for t in tokens if t not in cls._SEARCH_STOPWORDS]

    @classmethod
    def _token_score(cls, haystack: str, tokens: list[str]) -> int:
        """Number of query tokens present in the haystack.

        A server matches when *any* meaningful token hits, so "Figma design ui"
        finds the "figma" server. The score orders the best match first.
        """
        return sum(1 for token in tokens if token in haystack)

    def search_catalog(self, query: str = "", server: str | None = None) -> list[dict[str, Any]]:
        """Search known MCP servers and cached/connected tools by keyword.

        The query is treated as free text, not as an exact name: an agent
        asking for "Figma design ui" must find the configured "figma" server
        instead of being told no MCP server exists.
        """
        tokens = self._search_tokens(query)
        needle = (query or "").strip().lower()
        matches: list[dict[str, Any]] = []
        for entry in self.get_catalog_summary():
            # Only real configured MCP servers are activatable. Live-only
            # clients (such as the built-in `browser` MCP bridge managed by
            # BrowserManager) must never appear as `mcp_activate` targets.
            if entry.get("activatable") is False or entry.get("configured") is False:
                continue
            if server and entry["name"].lower() != server.strip().lower():
                continue
            if not entry["enabled"]:
                continue
            server_tools = entry["tools"]
            server_name = entry["name"].lower()
            transport = entry.get("transport") or "stdio"
            url = entry.get("url")
            # The server name is the primary signal: a configured server must
            # be discoverable even before it has ever been connected. The URL
            # is included too, so a remote server hosted at "mcp.figma.com"
            # still matches a "Figma" query even if it was renamed locally.
            server_score = self._token_score(server_name, tokens)
            if url:
                server_score = max(server_score, self._token_score(url.lower(), tokens))
            if not server_tools:
                if not tokens or server_score > 0:
                    matches.append(
                        {
                            "server": entry["name"],
                            "status": entry["status"],
                            "transport": transport,
                            "url": url,
                            "tool": None,
                            "qualified_name": None,
                            "description": (
                                f"Configured but not yet connected ({transport}"
                                + (f": {url}" if url else "")
                                + "); call mcp_activate(server=\"" + entry["name"] + "\") "
                                "to connect it and load its tools."
                            ),
                            "_score": server_score,
                        }
                    )
                continue

            for t in server_tools:
                hay = f"{entry['name']} {t['name']} {t['description']}".lower()
                score = self._token_score(hay, tokens)
                if server_score:
                    # A server-name hit already qualifies the whole server.
                    score = max(score, server_score)
                if not tokens or score > 0:
                    matches.append(
                        {
                            "server": entry["name"],
                            "status": entry["status"],
                            "transport": transport,
                            "url": url,
                            "tool": t["name"],
                            "qualified_name": f"{entry['name']}__{t['name']}",
                            "description": t["description"],
                            "_score": score,
                        }
                    )

        # Best matches first: exact server-name hits beat incidental hits.
        matches.sort(key=lambda m: (-m.pop("_score", 0), m["server"], m["tool"] or ""))
        return matches

    @staticmethod
    def _auth_hint(detail: str) -> str:
        """Explain what to do about an HTTP auth failure on a remote server."""
        lowered = detail.lower()
        if "401" in lowered or "403" in lowered or "unauthorized" in lowered or "forbidden" in lowered:
            return (
                " The server rejected the credentials. Remote MCP servers usually "
                "require an Authorization header: add one to this server's "
                "`headers` config (a KEYRING-backed or ${ENV_VAR} value is "
                "supported) and activate it again."
            )
        return ""

    async def activate_server_tools(
        self,
        server_name: str,
        registry: "ToolRegistry",
        tool_names: list[str] | None = None,
        namespace_sep: str = "__",
    ) -> tuple[MCPClient, list[str]]:
        """Lazily connect `server_name` and activate all (or filtered) tools in `registry`."""
        canonical = self.resolve_server_name(server_name)
        if canonical is not None:
            server_name = canonical
        cfg = self.config.mcp_servers.get(server_name)
        existing = self._clients.get(server_name)
        if cfg is None and existing is None:
            if server_name.strip().lower() == "browser":
                raise ValueError(
                    "Built-in browser tools are managed by KRYTH automatically and are "
                    "not a configured MCP server to activate. Use the `browser` tool "
                    "directly, or check `mcp_search()` for configured external MCP servers."
                )
            raise ValueError(f"Unknown MCP server: '{server_name}'")
        if cfg is None and existing is not None:
            # A live-only client (for example the built-in browser bridge) is
            # already active, but it has no configuration entry to reconnect
            # against. Report that state clearly instead of pretending it can
            # be activated like a configured server.
            if existing.status == MCPServerStatus.CONNECTED:
                return existing, []
            raise ValueError(
                f"MCP server '{server_name}' is not a configured server and cannot be activated."
            )
        if cfg is not None and not cfg.enabled:
            raise ValueError(f"MCP server '{server_name}' is disabled in configuration.")

        self._attached_registry = registry
        client = await self.connect_server(server_name, cfg or existing.config, registry=registry)  # type: ignore[union-attr]
        if client.status != MCPServerStatus.CONNECTED:
            if getattr(client, "auth_required", False):
                raise MCPAuthRequiredError(
                    server_name,
                    (cfg.url if cfg and cfg.url else getattr(existing.config, "url", "") or ""),
                    auth_type=getattr(client, "auth_type", None) or "oauth",
                    www_authenticate=getattr(client, "last_www_authenticate", None),
                    message=(
                        f"Sign in required for MCP server '{server_name}'. "
                        f"Reason: {getattr(client, 'last_error', None) or '401 Unauthorized'}"
                    ),
                )
            # Surface the real cause (auth required, DNS failure, bad command)
            # instead of a bare "failed to connect", so the agent can report
            # what is actually wrong rather than giving up on the integration.
            detail = getattr(client, "last_error", None)
            message = f"Failed to connect to MCP server '{server_name}'."
            if detail:
                message += f" Reason: {detail}{self._auth_hint(detail)}"
            raise RuntimeError(message)

        wanted = set(tool_names) if tool_names else None
        activated: list[str] = []
        for tool_info in client.tools:
            if wanted is not None and tool_info.name not in wanted and f"{server_name}{namespace_sep}{tool_info.name}" not in wanted:
                continue
            qname = self._qualified_name(client.name, tool_info.name, registry, namespace_sep)
            mcp_tool = MCPTool(
                tool_info=tool_info,
                client=client,
                config=self.config,
                name=qname,
            )
            registry.register_mcp_tool(mcp_tool, active=True, server_name=client.name)
            activated.append(qname)
        return client, activated

    @staticmethod
    def _qualified_name(
        server_name: str,
        tool_name: str,
        registry: "ToolRegistry",
        namespace_sep: str = "__",
    ) -> str:
        candidate = f"{server_name}{namespace_sep}{tool_name}"
        if candidate in getattr(registry, "_tools", {}):
            candidate = f"{server_name}{namespace_sep}mcp_{tool_name}"
        return candidate

    def register_server_tools(
        self,
        server_name: str,
        registry: "ToolRegistry",
        namespace_sep: str = "__",
        *,
        active: bool = True,
    ) -> int:
        """Register all discovered tools from a single connected MCP server."""
        client = self._clients.get(server_name)
        if client is None or client.status != MCPServerStatus.CONNECTED:
            return 0

        count = 0
        for tool_info in client.tools:
            tool_name = self._qualified_name(client.name, tool_info.name, registry, namespace_sep)
            mcp_tool = MCPTool(
                tool_info=tool_info,
                client=client,
                config=self.config,
                name=tool_name,
            )
            registry.register_mcp_tool(mcp_tool, active=active, server_name=client.name)
            count += 1
        return count

    async def initialize(self) -> None:
        """Load cached MCP catalogs and connect only servers marked `eager=True`."""
        if self._initialized:
            return

        self._load_catalog_cache()
        mcp_configs = self.config.mcp_servers
        if not mcp_configs:
            self._initialized = True
            return

        eager_items = [
            (name, cfg)
            for name, cfg in mcp_configs.items()
            if cfg.enabled and getattr(cfg, "eager", False)
        ]
        if eager_items:
            await asyncio.gather(
                *(self.connect_server(name, cfg) for name, cfg in eager_items),
                return_exceptions=True,
            )

        self._initialized = True

    def register_tools(self, registry: "ToolRegistry") -> int:
        """Register tools for already-connected (eager) servers into `registry`."""
        count = 0
        for client in self._clients.values():
            if client.status != MCPServerStatus.CONNECTED:
                continue
            for tool_info in client.tools:
                qname = self._qualified_name(client.name, tool_info.name, registry, "__")
                mcp_tool = MCPTool(
                    tool_info=tool_info,
                    client=client,
                    config=self.config,
                    name=qname,
                )
                registry.register_mcp_tool(mcp_tool, active=True, server_name=client.name)
                count += 1
        return count

    async def shutdown(self) -> None:
        disconnections = [client.disconnect() for client in self._clients.values()]
        await asyncio.gather(*disconnections, return_exceptions=True)
        self._clients.clear()
        self._initialized = False
