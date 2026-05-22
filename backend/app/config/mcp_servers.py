from __future__ import annotations

import os
from typing import List

from pydantic import BaseModel, Field

from app.core.config import settings


class MCPServerConfig(BaseModel):
    name: str
    url: str
    transport: str = "streamable_http"
    command: str = ""
    args: list[str] = Field(default_factory=list)
    enabled: bool = True
    description: str


def _env_bool(key: str, default: bool) -> bool:
    raw = os.getenv(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "enabled"}


# Environment variable pattern per server:
# - MCP_<NAME>_URL
# - MCP_<NAME>_ENABLED
# - MCP_<NAME>_DESCRIPTION
MCP_SERVERS: List[MCPServerConfig] = [
    MCPServerConfig(
        name="gmail",
        url=os.getenv("MCP_GMAIL_URL") or os.getenv("MCP_GMAIL_SERVER_URL", "http://localhost:3001"),
        transport="streamable_http",
        enabled=_env_bool("MCP_GMAIL_ENABLED", False),
        description=os.getenv(
            "MCP_GMAIL_DESCRIPTION",
            "Send and read emails via Gmail",
        ),
    ),
    MCPServerConfig(
        name="postgres",
        url=os.getenv("MCP_POSTGRES_URL") or os.getenv("MCP_POSTGRES_SERVER_URL", "http://localhost:3002"),
        transport="streamable_http",
        enabled=_env_bool("MCP_POSTGRES_ENABLED", False),
        description=os.getenv(
            "MCP_POSTGRES_DESCRIPTION",
            "Query and inspect PostgreSQL databases",
        ),
    ),
    MCPServerConfig(
        name="gdrive",
        url=os.getenv("MCP_GDRIVE_URL") or os.getenv("MCP_GDRIVE_SERVER_URL", "http://localhost:3003"),
        transport="streamable_http",
        enabled=_env_bool("MCP_GDRIVE_ENABLED", False),
        description=os.getenv(
            "MCP_GDRIVE_DESCRIPTION",
            "Read and manage Google Drive files",
        ),
    ),
]


def get_enabled_servers() -> List[MCPServerConfig]:
    # If research MCP mode is enabled, use only the explicit research server.
    if settings.RESEARCH_MCP_ENABLED:
        transport = (settings.RESEARCH_MCP_TRANSPORT or "streamable_http").strip().lower()
        return [
            MCPServerConfig(
                name="research_arxiv",
                url=(settings.RESEARCH_MCP_URL or "").strip(),
                transport=transport,
                command=(settings.RESEARCH_MCP_COMMAND or "").strip(),
                args=settings.research_mcp_args_list,
                enabled=True,
                description="Research arXiv MCP server",
            )
        ]

    selected = {name.strip().lower() for name in settings.mcp_enabled_servers_list if name.strip()}
    if selected:
        return [server for server in MCP_SERVERS if server.name.lower() in selected]
    return [server for server in MCP_SERVERS if server.enabled]
