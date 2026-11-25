from config.config import Config, MCPServerConfig
from tools.mcp.client import MCPClient, MCPServerStatus
import asyncio

from tools.mcp.mcp_tool import MCPTool
from tools.registry import ToolRegistry

class MCPManager:

    def __init__(self, config: Config):
        self.config = config
        self._clients: dict[str, MCPClient] = {}
        self._initialized = False

    @property
    def clients(self) -> list[MCPClient]:
        return list(self._clients.values())

    def get_client(self, name: str) -> MCPClient | None:
        return self._clients.get(name)

    async def connect_server(
        self,
        name: str,
        server_config: MCPServerConfig,
    ) -> MCPClient:
        """Connect (or reconnect) a single named MCP server on demand."""
        existing = self._clients.get(name)
        if existing is not None:
            if existing.status == MCPServerStatus.CONNECTED:
                return existing
            try:
                await existing.disconnect()
            except Exception:
                pass

        client = MCPClient(
            name=name,
            config=server_config,
            cwd=self.config.cwd,
        )
        self._clients[name] = client
        await asyncio.wait_for(client.connect(), timeout=server_config.startup_timeout)
        return client

    async def disconnect_server(self, name: str) -> None:
        """Disconnect and remove a single named MCP server."""
        client = self._clients.pop(name, None)
        if client is not None:
            await client.disconnect()

    def register_server_tools(
        self,
        server_name: str,
        registry: ToolRegistry,
        namespace_sep: str = "__",
    ) -> int:
        """Register all discovered tools from a single connected MCP server."""
        client = self._clients.get(server_name)
        if client is None or client.status != MCPServerStatus.CONNECTED:
            return 0

        count = 0
        for tool_info in client.tools:
            tool_name = f"{client.name}{namespace_sep}{tool_info.name}"
            # Prevent collisions with built-in core tools.
            if tool_name in getattr(registry, "_tools", {}):
                tool_name = f"{client.name}{namespace_sep}mcp_{tool_info.name}"
            mcp_tool = MCPTool(
                tool_info=tool_info,
                client=client,
                config=self.config,
                name=tool_name,
            )
            registry.register_mcp_tool(mcp_tool)
            count += 1
        return count

    async def initialize(self) -> None:

        if self._initialized:
            return
        
        mcp_configs = self.config.mcp_servers

        if not mcp_configs:
            return
        
        for name, server_config in mcp_configs.items():
            if not server_config.enabled:
                continue
            
            self._clients[name] = MCPClient(
                name=name,
                config=server_config,
                cwd=self.config.cwd,
            )
        
        connections = [
            asyncio.wait_for(client.connect(), timeout=client.config.startup_timeout) 
            for name, client in self._clients.items()
        ]

        await asyncio.gather(
            *connections, 
            return_exceptions=True
        )

        self._initialized = True
    
    def register_tools(self, registry: ToolRegistry) -> int:

        count = 0

        for client in self._clients.values():

            if client.status != MCPServerStatus.CONNECTED:
                continue

            for tool_info in client.tools:

                mcp_tool = MCPTool(
                    tool_info=tool_info,
                    client=client,
                    config=self.config,
                    name=f'{client.name}__{tool_info.name}',
                )
                registry.register_mcp_tool(mcp_tool)
                count += 1

        return count
    
    async def shutdown(self) -> None:

        disconnections = [client.disconnect() for client in self._clients.values()]

        await asyncio.gather(*disconnections, return_exceptions=True)

        self._clients.clear()
        self._initialized = False