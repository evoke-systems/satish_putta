from __future__ import annotations

import logging
import threading
import time
from typing import Any, List

from app.ai.mcp_toolkit import AMZURMCPToolkit
from app.ai.tools import get_legacy_tools
from app.core.config import settings

logger = logging.getLogger(__name__)

_MCP_CACHE_TTL_SECONDS = 60.0
_mcp_cache_at: float = 0.0
_mcp_cache_tools: list[Any] = []
_mcp_cache_statuses: list[dict[str, Any]] = []
_mcp_refreshing = False


def _terminal_info(message: str) -> None:
    logger.info(message)
    print(message, flush=True)


def _refresh_mcp_cache_blocking() -> None:
    global _mcp_cache_at, _mcp_cache_tools, _mcp_cache_statuses, _mcp_refreshing

    try:
        toolkit = AMZURMCPToolkit()
        _mcp_cache_tools = list(toolkit.get_tools())
        _mcp_cache_statuses = list(toolkit.get_server_statuses())
    except Exception as exc:
        logger.warning("[TOOLS] MCP refresh failed: %s", exc)
        _mcp_cache_tools = []
        if not _mcp_cache_statuses:
            _mcp_cache_statuses = [{"name": "research_arxiv", "status": "disconnected", "tools": 0}]
    finally:
        _mcp_cache_at = time.monotonic()
        _mcp_refreshing = False


def _kickoff_mcp_refresh_if_needed() -> None:
    global _mcp_refreshing
    if _mcp_refreshing:
        return
    _mcp_refreshing = True
    threading.Thread(target=_refresh_mcp_cache_blocking, daemon=True).start()


def _load_mcp_tools_cached(force_refresh: bool = False) -> tuple[list[Any], list[dict[str, Any]]]:
    global _mcp_cache_at, _mcp_cache_tools, _mcp_cache_statuses

    now = time.monotonic()
    if _mcp_cache_at and (now - _mcp_cache_at) < _MCP_CACHE_TTL_SECONDS:
        return list(_mcp_cache_tools), list(_mcp_cache_statuses)

    if force_refresh:
        _refresh_mcp_cache_blocking()
        return list(_mcp_cache_tools), list(_mcp_cache_statuses)

    # Non-blocking refresh: request paths should not freeze while MCP warms up.
    _kickoff_mcp_refresh_if_needed()

    if not _mcp_cache_statuses:
        _mcp_cache_statuses = [{"name": "research_arxiv", "status": "disconnected", "tools": 0}]

    return list(_mcp_cache_tools), list(_mcp_cache_statuses)


def get_mcp_server_statuses(force_refresh: bool = False) -> list[dict[str, Any]]:
    _, statuses = _load_mcp_tools_cached(force_refresh=force_refresh)
    return statuses


def get_available_tools() -> List[Any]:
    """Return tools based on MCP settings.

    Behavior:
    - USE_MCP_TOOLS=false: legacy tools only
    - USE_MCP_TOOLS=true: try MCP tools
      - if MCP unavailable, gracefully fall back to legacy tools
    """
    legacy_tools = get_legacy_tools()

    if not settings.USE_MCP_TOOLS:
        _terminal_info(f"[TOOLS] Loaded legacy tools count={len(legacy_tools)}")
        return legacy_tools

    mcp_tools, _ = _load_mcp_tools_cached()
    if mcp_tools:
        _terminal_info(f"[TOOLS] Loaded MCP tools count={len(mcp_tools)}")
        return mcp_tools

    logger.warning("[TOOLS] MCP enabled but unavailable; falling back to legacy tools count=%s", len(legacy_tools))
    print(f"[TOOLS] MCP unavailable -> fallback legacy count={len(legacy_tools)}", flush=True)
    return legacy_tools


class ConfigurableAgent:
    """Lightweight holder for LLM + prompt + selected tools.

    Keeps initialization logic centralized so callers can wire this into any
    specific LangChain/LangGraph agent constructor they use.
    """

    def __init__(self, llm: Any, system_prompt: str) -> None:
        self.llm = llm
        self.system_prompt = system_prompt
        self.tools = get_available_tools()

    def build_kwargs(self) -> dict[str, Any]:
        """Return normalized kwargs for downstream agent builders."""
        return {
            "llm": self.llm,
            "tools": self.tools,
            "system_prompt": self.system_prompt,
        }
