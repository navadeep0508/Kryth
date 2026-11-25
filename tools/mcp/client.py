import asyncio
from enum import Enum
import logging
import os
from pathlib import Path
from typing import Any
from fastmcp import Client
from fastmcp.client.transports import SSETransport, StdioTransport
from dataclasses import dataclass, field

from config.config import MCPServerConfig

logger = logging.getLogger(__name__)

class MCPServerStatus(str, Enum):
    
    DISCONNECTED = 'disconnected'
    CONNECTING = 'connecting'
    CONNECTED = 'connected'
    ERROR = 'error'

@dataclass
class MCPToolInfo:

    name: str
    description: str
    input_schema: dict[str, Any] = field(
        default_factory=dict
    )
    server_name: str = ""

class MCPClient:
    def __init__(
            self,
            name: str,
            config: MCPServerConfig,
            cwd: Path
    ) -> None:
        
        self.name = name
        self.config = config
        self.cwd = cwd
        self.status = MCPServerStatus.DISCONNECTED
        self._client: Client | None = None

        self._tools: dict[str, MCPToolInfo] = dict()
        self._in_flight_actions: set[str] = set()
    
    @property
    def tools(self) -> list[MCPToolInfo]:
        return list(self._tools.values())
    
    def _create_transport(self) -> StdioTransport | SSETransport:

        if self.config.command:
            env = os.environ.copy()
            env.update(self.config.env)
            return StdioTransport(
                command = self.config.command,
                args = list(self.config.args),
                env = env,
                cwd = str(self.config.cwd or self.cwd),
                log_file=Path(os.devnull)
            )
        else:
            return SSETransport(url=self.config.url)

    async def connect(self) -> None:

        if self.status == MCPServerStatus.CONNECTED:
            return
        
        self.status = MCPServerStatus.CONNECTING

        try:
            self._client = Client(
                transport=self._create_transport()
            )

            await self._client.__aenter__()

            tools = await self._client.list_tools()
            for tool in tools:
                self._tools[tool.name] = MCPToolInfo(
                    name=tool.name,
                    description=tool.description or "",
                    input_schema=tool.inputSchema if hasattr(tool, "inputSchema") else {},
                    server_name=self.name
                )
            
            self.status = MCPServerStatus.CONNECTED

        except Exception as e:
            logger.warning(f"Failed to connect to MCP server '{self.name}': {e}")
            self.status = MCPServerStatus.ERROR
            self._tools.clear()
    
    async def disconnect(self) -> None:

        if self._client:
            await self._client.__aexit__(
                None,
                None,
                None,
            )

            self._client = None
        
        self._tools.clear()
        self.status = MCPServerStatus.DISCONNECTED
    
    async def reconnect(self) -> None:
        """Disconnect (best-effort) and re-establish the MCP client connection."""
        try:
            await self.disconnect()
        except Exception:
            self._client = None
            self.status = MCPServerStatus.DISCONNECTED
        await asyncio.wait_for(self.connect(), timeout=self.config.startup_timeout)

    async def call_tool(
            self,
            tool_name: str,
            arguments: dict[str, Any],
            timeout: float | None = None,
    ):
        if not self._client or self.status != MCPServerStatus.CONNECTED:
            raise RuntimeError(f'Not connected to the server: {self.name}')

        try:
            coro = self._client.call_tool(
                tool_name,
                arguments,
                timeout=timeout,
                raise_on_error=False,
            )
            if timeout is not None:
                result = await asyncio.wait_for(coro, timeout=timeout + 2.0)
            else:
                result = await coro
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            # A per-call timeout does not necessarily mean the MCP stdio server
            # crashed, so keep transport status intact and let caller handle it.
            raise
        except Exception as exc:
            # Application-level ToolError must never poison the connection;
            # only transport/process failures mark the client as ERROR.
            if exc.__class__.__name__ != "ToolError":
                self.status = MCPServerStatus.ERROR
            raise

        output = []
        for item in result.content:
            if hasattr(item, "text"):
                output.append(item.text)
            else:
                output.append(str(item))
        
        structured = getattr(result, "structuredContent", None)
        if not output and structured is not None:
            import json
            output.append(json.dumps(structured, indent=2, ensure_ascii=False))

        return {
            'output': '\n'.join(output),
            'is_error': result.is_error,
            'structured': structured,
        }