"""Lazy discovery and on-demand activation meta-tools for MCP servers."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Awaitable, Callable
from pydantic import BaseModel, Field

from config.config import Config
from tools.base import Tool, ToolConfirmation, ToolInvocation, ToolKind, ToolResult
from tools.mcp.auth import MCPAuthRequiredError, discover_oauth_metadata

if TYPE_CHECKING:
    from tools.mcp.manager import MCPManager
    from tools.registry import ToolRegistry


class MCPSearchParams(BaseModel):
    query: str = Field(
        default="",
        description="Keyword filter to search configured/cached MCP servers and tool names.",
    )
    server: str | None = Field(
        default=None,
        description="Optional exact MCP server name to filter results.",
    )


class MCPActivateParams(BaseModel):
    server: str = Field(
        description="Configured MCP server name to connect and activate.",
    )
    tools: list[str] | None = Field(
        default=None,
        description="Optional list of specific tool names to activate on this server (omit to activate all server tools).",
    )


class MCPSearchTool(Tool):
    """Search configured and cached MCP servers/tools without spawning processes."""

    name = "mcp_search"
    description = (
        "Search configured MCP servers and their cached tools with FREE TEXT (e.g. "
        "query=\"Figma design ui\"), without spawning idle server processes. A result with "
        "tool=null means the server is configured but not yet connected - call "
        "`mcp_activate(server=...)` to connect it and load its tools. Call with no query to "
        "list every configured server."
    )
    kind = ToolKind.READ
    schema = MCPSearchParams

    def __init__(self, config: Config, mcp_manager: "MCPManager | None" = None) -> None:
        super().__init__(config)
        self._mcp_manager = mcp_manager

    def set_mcp_manager(self, manager: "MCPManager") -> None:
        self._mcp_manager = manager

    def is_mutating(self, params: dict[str, Any]) -> bool:
        return False

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        if self._mcp_manager is None:
            return ToolResult.error_result("MCPManager is not initialized for this session.")
        params = MCPSearchParams(**invocation.params)
        matches = self._mcp_manager.search_catalog(query=params.query, server=params.server)
        summary = self._mcp_manager.get_catalog_summary()
        configured = [
            {
                "server": entry["name"],
                "status": entry["status"],
                "transport": entry.get("transport"),
                "url": entry.get("url"),
            }
            for entry in summary
            if entry.get("enabled")
            and entry.get("configured", True) is not False
            and entry.get("activatable", True) is not False
        ]
        builtin = [
            {
                "name": entry["name"],
                "status": entry.get("status"),
                "reason": "Built-in browser tool; already available as `browser`, not an MCP server to activate.",
            }
            for entry in summary
            if entry.get("builtin")
        ]
        builtin_note = ""
        if builtin and not matches:
            builtin_note = (
                " Built-in browser tools are already available as the `browser` tool and "
                "are not MCP servers to activate with mcp_activate: "
                + json.dumps({"builtin_tools": builtin}, ensure_ascii=False)
            )
        if not matches:
            # An empty result must never read as "MCP is not available". List
            # the configured servers so the agent can activate one directly.
            if configured:
                message = (
                    "No MCP server or tool matched that query, but these servers ARE "
                    "configured - activate the closest one with mcp_activate(server=...), "
                    "or call mcp_search() with no query to list all of them:\n"
                    + json.dumps({"configured_servers": configured}, indent=2, ensure_ascii=False)
                )
            else:
                message = (
                    "No matching configured MCP servers/tools found, and no MCP servers "
                    "are configured in this workspace."
                )
            return ToolResult.success_result(
                message + builtin_note,
                metadata={
                    "matches": [],
                    "configured_servers": configured,
                    "builtin_tools": builtin,
                },
            )
        return ToolResult.success_result(
            json.dumps({"matches": matches}, indent=2, ensure_ascii=False),
            metadata={"matches": matches, "configured_servers": configured, "builtin_tools": builtin},
        )


class MCPActivateTool(Tool):
    """Lazily connect a configured MCP server and promote its tools into the active registry."""

    name = "mcp_activate"
    description = (
        "Connect an enabled MCP server on demand via the official MCP SDK and activate its "
        "tools so they become callable on the next turn."
    )
    kind = ToolKind.MCP
    schema = MCPActivateParams

    def __init__(
        self,
        config: Config,
        mcp_manager: "MCPManager | None" = None,
        registry: "ToolRegistry | None" = None,
    ) -> None:
        super().__init__(config)
        self._mcp_manager = mcp_manager
        self._registry = registry
        self._auth_requester: Callable[..., Awaitable[dict[str, Any]]] | None = None

    def set_context(self, manager: "MCPManager", registry: "ToolRegistry") -> None:
        self._mcp_manager = manager
        self._registry = registry

    def set_auth_requester(
        self,
        requester: Callable[..., Awaitable[dict[str, Any]]] | None,
    ) -> None:
        """Bind session-level suspension callback when activating a 401 MCP server mid-chat."""
        self._auth_requester = requester

    def _canonical_server(self, server: str) -> str:
        if self._mcp_manager is not None and hasattr(self._mcp_manager, "resolve_server_name"):
            try:
                resolved = self._mcp_manager.resolve_server_name(server)
            except Exception:
                resolved = None
            if resolved:
                return resolved
        return server

    def is_mutating(self, params: dict[str, Any]) -> bool:
        server = self._canonical_server(str((params or {}).get("server") or "").strip())
        # Reusing an already-connected server is non-mutating; launching a new process requires policy approval.
        if self._mcp_manager is not None and server:
            existing = self._mcp_manager.get_client(server)
            if existing is not None and existing.status.value == "connected":
                return False
        return True

    async def get_confirmation(self, invocation: ToolInvocation) -> ToolConfirmation | None:
        if not self.is_mutating(invocation.params):
            return None
        server = self._canonical_server(str((invocation.params or {}).get("server") or "").strip())
        cfg = self.config.mcp_servers.get(server)
        cmd_desc = f"{cfg.command} {' '.join(cfg.args)}".strip() if cfg and cfg.command else (cfg.url if cfg else server)
        return ToolConfirmation(
            tool_name=self.name,
            params=invocation.params,
            description=f"Connect MCP server '{server}' ({cmd_desc})",
            command=cmd_desc if cfg and cfg.command else None,
            is_dangerous=False,
            risk_level="medium",
        )

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        if self._mcp_manager is None or self._registry is None:
            return ToolResult.error_result("MCP runtime is not initialized for this session.")
        params = MCPActivateParams(**invocation.params)
        canonical_server = self._canonical_server(params.server)
        try:
            client, activated = await self._mcp_manager.activate_server_tools(
                canonical_server,
                self._registry,
                tool_names=params.tools,
            )
        except MCPAuthRequiredError as auth_err:
            metadata = None
            try:
                metadata = await discover_oauth_metadata(
                    auth_err.server_url,
                    www_authenticate=auth_err.www_authenticate,
                    timeout=5.0,
                )
            except Exception:
                metadata = None
            discovered_type = "oauth" if metadata is not None else "bearer"
            if self._auth_requester is None:
                return ToolResult.error_result(
                    f"Authentication required for MCP server '{params.server}' ({discovered_type}).",
                    metadata={
                        "error_retryable": False,
                        "auth_required": True,
                        "auth_type": discovered_type,
                        "server": params.server,
                    },
                )
            auth_outcome = await self._auth_requester(
                server_name=canonical_server,
                server_url=auth_err.server_url,
                auth_type=discovered_type,
                call_id=invocation.call_id,
            )
            if not auth_outcome.get("authorized"):
                return ToolResult.error_result(
                    str(
                        auth_outcome.get("message")
                        or f"Sign in for MCP server '{params.server}' was cancelled."
                    ),
                    metadata={
                        "error_retryable": False,
                        "auth_required": True,
                        "auth_type": discovered_type,
                        "server": params.server,
                    },
                )
            try:
                client, activated = await self._mcp_manager.activate_server_tools(
                    canonical_server,
                    self._registry,
                    tool_names=params.tools,
                )
            except Exception as retry_exc:
                detail = str(retry_exc) or retry_exc.__class__.__name__
                return ToolResult.error_result(
                    f"Failed to activate MCP server '{params.server}' after sign-in: {detail}",
                    metadata={"error_retryable": False},
                )
        except (ValueError, RuntimeError) as exc:
            return ToolResult.error_result(str(exc), metadata={"error_retryable": False})
        except Exception as exc:
            detail = str(exc) or exc.__class__.__name__
            return ToolResult.error_result(f"Failed to activate MCP server '{params.server}': {detail}")

        tool_summaries = [
            {"name": f"{client.name}__{t.name}", "description": t.description}
            for t in client.tools
            if f"{client.name}__{t.name}" in activated or f"{client.name}__mcp_{t.name}" in activated
        ]
        return ToolResult.success_result(
            json.dumps(
                {
                    "server": canonical_server,
                    "status": client.status.value,
                    "activated_tools": activated,
                    "tools": tool_summaries,
                },
                indent=2,
                ensure_ascii=False,
            ),
            metadata={"server": canonical_server, "activated_tools": activated},
        )
