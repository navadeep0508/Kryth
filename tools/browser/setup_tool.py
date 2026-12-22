"""Built-in `browser_setup` tool for on-demand KRYTH Browser activation."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from config.config import Config
from tools.base import Tool, ToolInvocation, ToolKind, ToolResult
from tools.browser.manager import BrowserManager, BrowserState


class BrowserSetupParams(BaseModel):
    """Parameters for activating KRYTH Browser capabilities."""

    require_extension: bool = Field(
        default=False,
        description=(
            "If true, fail fast with setup instructions when the Chrome/Edge "
            "extension is not yet connected."
        ),
    )


class BrowserSetupTool(Tool):
    """Ensure KRYTH Browser is installed, connected via MCP, and registered."""

    name = "browser_setup"
    description = (
        "Activate the EXTERNAL KRYTH Browser extension tools (`browser__*`) for "
        "Chrome/Edge. Use this ONLY when the built-in `browser` tool is absent. "
        "Never call it when the internal `browser` tool is available: that tool "
        "needs no setup and no extension. Automatically installs `bsk` if "
        "missing, checks extension readiness, connects `bsk mcp`, and registers "
        "the external browser tools for use on the next turn."
    )
    kind = ToolKind.MCP
    schema = BrowserSetupParams

    def __init__(
        self,
        config: Config,
        browser_manager: BrowserManager | None = None,
    ) -> None:
        super().__init__(config)
        self._browser_manager = browser_manager

    def set_browser_manager(self, manager: BrowserManager) -> None:
        self._browser_manager = manager

    def is_mutating(self, params: dict[str, Any]) -> bool:
        # Setup installs the CLI, starts the daemon and connects an MCP server.
        # It is not a cheap read: it must use the default tool deadline (120s),
        # not the 5s read deadline, or setup is cancelled while still starting.
        return True

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        if self._browser_manager is None:
            return ToolResult.error_result(
                "BrowserManager is not initialized for this session."
            )

        params = BrowserSetupParams(**invocation.params)
        # Fast-path: reuse an already-ready, connected browser session without
        # re-running CLI diagnostics or re-registering tools.
        mcp_client = self._browser_manager.mcp_manager.get_client("browser")
        if (
            self._browser_manager.state == BrowserState.READY
            and mcp_client is not None
            and mcp_client.status.value == "connected"
            and self._browser_manager.registered_tools
        ):
            tools = self._browser_manager.registered_tools
            return ToolResult.success_result(
                f"Browser already connected ({len(tools)} tools ready).\n"
                f"Version: {self._browser_manager.check_version()}\n"
                f"Registered tools: {', '.join(tools)}\n"
                "Proceed with Stage A observation (`browser__bsk_session(action=\"open\"|\"sync\")`), then use `browser_execute_plan` for 2+ predictable steps.",
                metadata={
                    "state": BrowserState.READY.value,
                    "version": self._browser_manager.check_version(),
                    "registered_tools": tools,
                    "reused_connection": True,
                },
            )

        result = await self._browser_manager.ensure_ready(
            progress_callback=invocation.report_progress,
            require_extension=params.require_extension,
        )

        if result.state == BrowserState.NEEDS_EXTENSION:
            return ToolResult.error_result(
                f"{result.message}\n\nDo NOT fall back to web search or HTTP fetch when "
                "browser interaction/inspection was requested; present these setup steps and stop.",
                metadata={
                    "state": result.state.value,
                    "readiness": (
                        result.extension_status.readiness.value
                        if result.extension_status
                        else "unknown"
                    ),
                    "extension_path": (
                        str(result.extension_status.extension_path)
                        if result.extension_status and result.extension_status.extension_path
                        else None
                    ),
                    "error_retryable": False,
                },
            )

        if not result.ready:
            return ToolResult.error_result(
                result.error or result.message or "Failed to initialize KRYTH Browser.",
                metadata={
                    "state": result.state.value,
                    "error_retryable": False,
                },
            )

        tools_list = ", ".join(result.registered_tools) if result.registered_tools else "(none)"
        lines = [
            result.message,
            f"Version: {result.version}",
            f"Registered tools: {tools_list}",
            "Proceed with Stage A (`browser__bsk_session` to observe `@eN` refs if needed), then prefer `browser_execute_plan` for 2+ predictable steps (or `browser__*` for single actions).",
        ]
        if result.extension_status and not result.extension_status.connected:
            lines.append("")
            lines.append("Extension note:")
            lines.append(result.extension_status.instructions or result.extension_status.message)

        return ToolResult.success_result(
            "\n".join(lines),
            metadata={
                "state": result.state.value,
                "version": result.version,
                "registered_tools": result.registered_tools,
                "extension_connected": (
                    result.extension_status.connected if result.extension_status else False
                ),
            },
        )
