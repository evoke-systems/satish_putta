from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any, List

from app.config.mcp_servers import MCPServerConfig, get_enabled_servers

logger = logging.getLogger(__name__)

_MCP_INIT_TIMEOUT_SECONDS = 12.0
_MCP_CALL_TIMEOUT_SECONDS = 30.0


def _short_error(exc: Exception) -> str:
    return f"{exc.__class__.__name__}: {exc}"

try:
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    from mcp.client.streamable_http import streamablehttp_client
except Exception as exc:  # pragma: no cover - import-time environment variance
    ClientSession = None  # type: ignore[assignment]
    StdioServerParameters = None  # type: ignore[assignment]
    stdio_client = None  # type: ignore[assignment]
    streamablehttp_client = None  # type: ignore[assignment]
    _MCP_CLIENT_IMPORT_ERROR = exc
else:
    _MCP_CLIENT_IMPORT_ERROR = None

try:
    from langchain_mcp import MCPToolkit
except Exception as exc:  # pragma: no cover - import-time environment variance
    MCPToolkit = None  # type: ignore[assignment]
    _MCP_IMPORT_ERROR = exc
else:
    _MCP_IMPORT_ERROR = None


class MCPDirectTool:
    def __init__(self, server: MCPServerConfig, name: str, description: str = "") -> None:
        self.server = server
        self.name = name
        self.description = description

    async def ainvoke(self, arguments: dict[str, Any] | None = None) -> Any:
        if ClientSession is None:
            raise RuntimeError(f"MCP client import unavailable: {_MCP_CLIENT_IMPORT_ERROR}")

        payload = arguments or {}
        transport = (self.server.transport or "streamable_http").strip().lower()

        if transport == "stdio":
            if stdio_client is None or StdioServerParameters is None:
                raise RuntimeError(f"MCP stdio client import unavailable: {_MCP_CLIENT_IMPORT_ERROR}")
            if not self.server.command:
                raise RuntimeError("MCP stdio transport requires command")

            server_params = StdioServerParameters(command=self.server.command, args=self.server.args or [])
            async with stdio_client(server_params) as streams:
                read_stream, write_stream = streams[0], streams[1]
                async with ClientSession(read_stream, write_stream) as session:
                    await asyncio.wait_for(session.initialize(), timeout=_MCP_INIT_TIMEOUT_SECONDS)
                    result = await asyncio.wait_for(
                        session.call_tool(self.name, payload),
                        timeout=_MCP_CALL_TIMEOUT_SECONDS,
                    )
                    return self._normalize_call_result(result)

        if streamablehttp_client is None:
            raise RuntimeError(f"MCP HTTP client import unavailable: {_MCP_CLIENT_IMPORT_ERROR}")

        async with streamablehttp_client(self.server.url) as streams:
            read_stream, write_stream = streams[0], streams[1]
            async with ClientSession(read_stream, write_stream) as session:
                await asyncio.wait_for(session.initialize(), timeout=_MCP_INIT_TIMEOUT_SECONDS)
                result = await asyncio.wait_for(
                    session.call_tool(self.name, payload),
                    timeout=_MCP_CALL_TIMEOUT_SECONDS,
                )
                return self._normalize_call_result(result)

    def invoke(self, arguments: dict[str, Any] | None = None) -> Any:
        return _run_coro_blocking(self.ainvoke(arguments))

    def _normalize_call_result(self, result: Any) -> Any:
        content = getattr(result, "content", None)
        if content is None:
            return result

        text_parts: list[str] = []
        if isinstance(content, list):
            for item in content:
                if isinstance(item, str):
                    text_parts.append(item)
                    continue
                item_text = getattr(item, "text", None)
                if isinstance(item_text, str):
                    text_parts.append(item_text)
        elif isinstance(content, str):
            text_parts.append(content)

        if text_parts:
            return "\n".join(part for part in text_parts if part)
        return result


class AMZURMCPToolkit:
    def __init__(self) -> None:
        self.servers: List[MCPServerConfig] = get_enabled_servers()
        self.toolkits: List[Any] = []
        self.direct_tools: List[MCPDirectTool] = []
        self.server_statuses: dict[str, dict[str, Any]] = {
            server.name: {"name": server.name, "status": "disconnected", "tools": 0}
            for server in self.servers
        }
        self._connect_servers()

    def _connect_servers(self) -> None:
        if not self.servers:
            logger.info("[MCP] No enabled MCP servers configured")
            return

        for server in self.servers:
            try:
                connected = False
                tool_count = 0

                direct_tools = self._list_server_tools_direct(server)
                if direct_tools:
                    self.direct_tools.extend(direct_tools)
                    tool_count += len(direct_tools)
                    connected = True

                # Prefer direct MCP client path. The langchain_mcp fallback can
                # introduce long blocking delays; only use it if direct client
                # imports are unavailable in this runtime.
                if not connected and MCPToolkit is not None and ClientSession is None:
                    toolkit = self._build_toolkit(server)

                    connect_fn = getattr(toolkit, "connect", None)
                    if callable(connect_fn):
                        connect_fn()

                    self.toolkits.append(toolkit)
                    tool_count += self._count_tools(toolkit)
                    connected = True

                if not connected:
                    raise RuntimeError("No MCP connection strategy succeeded")

                self.server_statuses[server.name] = {
                    "name": server.name,
                    "status": "connected",
                    "tools": tool_count,
                }
                logger.info("[MCP] Connected server name=%s url=%s tools=%s", server.name, server.url, tool_count)
            except Exception as exc:
                self.server_statuses[server.name] = {
                    "name": server.name,
                    "status": "disconnected",
                    "tools": 0,
                }
                logger.warning(
                    "[MCP] Optional server unavailable name=%s url=%s reason=%s",
                    server.name,
                    server.url,
                    _short_error(exc),
                )

        if ClientSession is None:
            logger.warning("[MCP] direct client import failed: %s", _MCP_CLIENT_IMPORT_ERROR)
        if MCPToolkit is None:
            logger.warning("[MCP] langchain_mcp import failed: %s", _MCP_IMPORT_ERROR)

    def _list_server_tools_direct(self, server: MCPServerConfig) -> List[MCPDirectTool]:
        if ClientSession is None:
            return []

        async def _list() -> List[MCPDirectTool]:
            transport = (server.transport or "streamable_http").strip().lower()
            if transport == "stdio":
                if stdio_client is None or StdioServerParameters is None or not server.command:
                    return []
                server_params = StdioServerParameters(command=server.command, args=server.args or [])
                async with stdio_client(server_params) as streams:
                    read_stream, write_stream = streams[0], streams[1]
                    async with ClientSession(read_stream, write_stream) as session:
                        await asyncio.wait_for(session.initialize(), timeout=_MCP_INIT_TIMEOUT_SECONDS)
                        listed = await asyncio.wait_for(session.list_tools(), timeout=_MCP_INIT_TIMEOUT_SECONDS)
                        raw_tools = getattr(listed, "tools", []) or []
                        resolved: list[MCPDirectTool] = []
                        for tool in raw_tools:
                            name = getattr(tool, "name", "")
                            if not name:
                                continue
                            description = getattr(tool, "description", "") or ""
                            resolved.append(MCPDirectTool(server=server, name=str(name), description=str(description)))
                        return resolved

            if streamablehttp_client is None:
                return []

            async with streamablehttp_client(server.url) as streams:
                read_stream, write_stream = streams[0], streams[1]
                async with ClientSession(read_stream, write_stream) as session:
                    await asyncio.wait_for(session.initialize(), timeout=_MCP_INIT_TIMEOUT_SECONDS)
                    listed = await asyncio.wait_for(session.list_tools(), timeout=_MCP_INIT_TIMEOUT_SECONDS)
                    raw_tools = getattr(listed, "tools", []) or []
                    resolved: list[MCPDirectTool] = []
                    for tool in raw_tools:
                        name = getattr(tool, "name", "")
                        if not name:
                            continue
                        description = getattr(tool, "description", "") or ""
                        resolved.append(MCPDirectTool(server=server, name=str(name), description=str(description)))
                    return resolved

        return _run_coro_blocking(_list(), timeout=_MCP_INIT_TIMEOUT_SECONDS + 2.0)

    def _count_tools(self, toolkit: Any) -> int:
        try:
            getter = getattr(toolkit, "get_tools", None)
            if callable(getter):
                return len(getter() or [])

            alt_getter = getattr(toolkit, "get_available_tools", None)
            if callable(alt_getter):
                return len(alt_getter() or [])

            tools_attr = getattr(toolkit, "tools", None)
            if callable(tools_attr):
                return len(tools_attr() or [])
            if isinstance(tools_attr, list):
                return len(tools_attr)
        except Exception:
            return 0
        return 0

    def _build_toolkit(self, server: MCPServerConfig) -> Any:
        last_error: Exception | None = None

        builders = [
            lambda: MCPToolkit(name=server.name, server_url=server.url, description=server.description),
            lambda: MCPToolkit(name=server.name, url=server.url, description=server.description),
            lambda: MCPToolkit(server_url=server.url),
            lambda: MCPToolkit(url=server.url),
        ]

        class_builder = getattr(MCPToolkit, "from_server", None)
        if callable(class_builder):
            builders.insert(0, lambda: class_builder(name=server.name, url=server.url, description=server.description))

        class_builder_url = getattr(MCPToolkit, "from_server_url", None)
        if callable(class_builder_url):
            builders.insert(0, lambda: class_builder_url(server.url))

        for build in builders:
            try:
                toolkit = build()
                if toolkit is not None:
                    return toolkit
            except Exception as exc:
                last_error = exc

        raise RuntimeError(f"Unable to initialize MCP toolkit for server '{server.name}'") from last_error

    def get_tools(self) -> List[Any]:
        all_tools: List[Any] = list(self.direct_tools)

        for toolkit in self.toolkits:
            try:
                getter = getattr(toolkit, "get_tools", None)
                if callable(getter):
                    tools = getter() or []
                    all_tools.extend(tools)
                    continue

                alt_getter = getattr(toolkit, "get_available_tools", None)
                if callable(alt_getter):
                    tools = alt_getter() or []
                    all_tools.extend(tools)
                    continue

                tools_attr = getattr(toolkit, "tools", None)
                if callable(tools_attr):
                    tools = tools_attr() or []
                    all_tools.extend(tools)
                elif isinstance(tools_attr, list):
                    all_tools.extend(tools_attr)
            except Exception as exc:
                logger.warning("[MCP] Toolkit tool fetch failed: %s", _short_error(exc))

        return all_tools

    def is_available(self) -> bool:
        return bool(self.servers) and bool(self.get_tools())

    def get_server_statuses(self) -> List[dict[str, Any]]:
        return [self.server_statuses[server.name] for server in self.servers]


def _run_coro_blocking(coro: Any, timeout: float | None = None) -> Any:
    """Run an async coroutine from sync code, even if current thread has a running loop."""
    async def _with_timeout() -> Any:
        if timeout is None:
            return await coro
        return await asyncio.wait_for(coro, timeout=timeout)

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_with_timeout())

    result: dict[str, Any] = {}
    error: dict[str, BaseException] = {}

    def runner() -> None:
        try:
            result["value"] = asyncio.run(_with_timeout())
        except BaseException as exc:
            error["exc"] = exc

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    thread.join(timeout=timeout)

    if thread.is_alive():
        raise TimeoutError("MCP coroutine execution timed out")

    if "exc" in error:
        raise error["exc"]
    return result.get("value")
