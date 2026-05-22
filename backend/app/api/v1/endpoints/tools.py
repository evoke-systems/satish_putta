from __future__ import annotations

from fastapi import APIRouter, Depends

from app.ai.agent import get_mcp_server_statuses
from app.core.config import settings
from app.core.deps import get_current_user
from app.models.user import User

router = APIRouter(prefix="/api/v1/tools", tags=["tools"])
@router.post("/status")
async def tools_status(current_user: User = Depends(get_current_user)) -> dict[str, object]:
    _ = current_user

    available_servers = get_mcp_server_statuses(force_refresh=True)
    mcp_enabled = any(server.get("status") == "connected" for server in available_servers)
    available_tools = [
        "search_papers",
        "get_paper_data",
        "get_full_paper_text",
        "list_categories",
        "update_categories",
    ] if mcp_enabled else []

    return {
        "mcp_enabled": mcp_enabled,
        "use_mcp_tools": settings.USE_MCP_TOOLS,
        "available_servers": available_servers,
        "available_tools": available_tools,
    }
