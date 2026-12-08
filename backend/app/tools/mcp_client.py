from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)


class McpServerConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=60)
    transport: Literal["stdio", "sse"] = "stdio"
    command: str | None = None
    args: tuple[str, ...] = ()
    url: str | None = None
    enabled: bool = False


class McpConfigFile(BaseModel):
    model_config = ConfigDict(frozen=True)

    servers: tuple[McpServerConfig, ...] = ()


@dataclass(frozen=True)
class DiscoveredMcpTool:
    qualified_name: str
    server_name: str
    tool_name: str
    description: str
    input_schema: dict[str, Any]


class McpPluginManager:
    """Reads configs/mcp_servers.yaml and discovers external MCP tools dynamically."""

    def __init__(self, config_path: Path) -> None:
        self._config_path = config_path
        self._servers: list[McpServerConfig] = []
        self._tools: dict[str, DiscoveredMcpTool] = {}

    @property
    def discovered_tools(self) -> dict[str, DiscoveredMcpTool]:
        return dict(self._tools)

    @property
    def servers(self) -> list[McpServerConfig]:
        return list(self._servers)

    async def reload(self) -> list[DiscoveredMcpTool]:
        self._tools.clear()
        if not self._config_path.exists():
            self._servers = []
            return []

        raw = yaml.safe_load(self._config_path.read_text(encoding="utf-8")) or {}
        cfg = McpConfigFile.model_validate(raw)
        self._servers = list(cfg.servers)

        for server in self._servers:
            if not server.enabled:
                continue
            try:
                found = await self._discover_server_tools(server)
                for tool in found:
                    self._tools[tool.qualified_name] = tool
            except Exception as exc:
                logger.warning("MCP server '%s' discovery failed: %s", server.name, exc)
        return list(self._tools.values())

    async def _discover_server_tools(self, server: McpServerConfig) -> list[DiscoveredMcpTool]:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        if server.transport == "stdio" and server.command:
            params = StdioServerParameters(command=server.command, args=list(server.args))
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    res = await session.list_tools()
                    return [
                        DiscoveredMcpTool(
                            qualified_name=f"mcp__{server.name}__{t.name}",
                            server_name=server.name,
                            tool_name=t.name,
                            description=t.description or f"MCP tool from {server.name}",
                            input_schema=dict(t.inputSchema or {}),
                        )
                        for t in res.tools
                    ]
        if server.transport == "sse" and server.url:
            from mcp.client.sse import sse_client

            async with sse_client(server.url) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    res = await session.list_tools()
                    return [
                        DiscoveredMcpTool(
                            qualified_name=f"mcp__{server.name}__{t.name}",
                            server_name=server.name,
                            tool_name=t.name,
                            description=t.description or f"MCP tool from {server.name}",
                            input_schema=dict(t.inputSchema or {}),
                        )
                        for t in res.tools
                    ]
        return []

    async def call_tool(self, qualified_name: str, arguments: dict[str, Any]) -> str:
        tool = self._tools.get(qualified_name)
        if tool is None:
            return f"Unknown MCP tool: {qualified_name}"
        server = next((s for s in self._servers if s.name == tool.server_name), None)
        if server is None:
            return f"MCP server '{tool.server_name}' not configured"

        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        if server.transport == "stdio" and server.command:
            params = StdioServerParameters(command=server.command, args=list(server.args))
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(tool.tool_name, arguments=arguments)
                    return str(result.content)[:4000]
        if server.transport == "sse" and server.url:
            from mcp.client.sse import sse_client

            async with sse_client(server.url) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(tool.tool_name, arguments=arguments)
                    return str(result.content)[:4000]
        return f"Unsupported MCP transport for {server.name}"
