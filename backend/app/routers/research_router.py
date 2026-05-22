from __future__ import annotations

import json
import logging
import asyncio

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.agents.research_agent import fetch_papers, fetch_papers_mcp, generate_digest

router = APIRouter(prefix="/api/research", tags=["research"])
logger = logging.getLogger(__name__)


class ResearchStreamRequest(BaseModel):
    query: str
    max_papers: int = 5


def _to_sse(data: dict) -> str:
    return f"data: {json.dumps(data, ensure_ascii=True)}\n\n"


async def _event_generator(query_raw: str, max_papers_raw: int, source_mode_raw: str):
    try:
        query = query_raw.strip()
        if not query:
            logger.warning("[RESEARCH_AGENT] rejected request | reason=empty_query")
            yield _to_sse({"status": "error", "error": "query is required", "papers": []})
            return

        max_papers = max(1, min(max_papers_raw, 10))
        source_mode = (source_mode_raw or "arxiv").strip().lower()
        if source_mode not in {"arxiv", "mcp"}:
            source_mode = "arxiv"

        logger.info(
            "[RESEARCH_AGENT] stream start mode=%s query='%s' max_papers=%s",
            source_mode,
            query,
            max_papers,
        )

        start_msg = "Searching arXiv..." if source_mode == "arxiv" else "Searching MCP tools..."
        yield _to_sse({"status": "searching", "content": start_msg, "papers": [], "source_mode": source_mode})
        if source_mode == "mcp":
            papers = await asyncio.to_thread(fetch_papers_mcp, query, max_papers)
        else:
            papers = await asyncio.to_thread(fetch_papers, query, max_papers)

        yield _to_sse({
            "status": "analyzing",
            "content": f"Analyzing {len(papers)} papers...",
            "papers": papers,
            "source_mode": source_mode,
        })

        digest = await asyncio.to_thread(generate_digest, papers, query, source_mode)
        yield _to_sse({"status": "complete", "content": digest, "papers": papers, "source_mode": source_mode})

        logger.info("[RESEARCH_AGENT] stream complete query='%s' source_mode=%s", query, source_mode)
    except Exception as exc:
        logger.exception("[RESEARCH_AGENT] stream error | message=%s", str(exc))
        yield _to_sse({"status": "error", "error": str(exc), "papers": []})


@router.get("/stream")
async def stream_research_digest_get(
    request: Request,
    query: str = Query(..., min_length=1),
    max_papers: int = Query(5, ge=1, le=12),
    source_mode: str | None = Query(None),
):
    source_mode = (source_mode or getattr(request.state, "research_source_mode", "arxiv")).strip().lower()
    if source_mode not in {"arxiv", "mcp"}:
        source_mode = "arxiv"
    logger.info("[RESEARCH_AGENT] GET /stream endpoint called | query='%s' max_papers=%s source_mode=%s", query, max_papers, source_mode)
    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(
        _event_generator(query_raw=query, max_papers_raw=max_papers, source_mode_raw=source_mode),
        media_type="text/event-stream",
        headers=headers,
    )


@router.post("/stream")
async def stream_research_digest_post(request: Request, body: ResearchStreamRequest):
    source_mode = getattr(request.state, "research_source_mode", "arxiv")
    logger.info("[RESEARCH_AGENT] POST /stream endpoint called | query='%s' max_papers=%s source_mode=%s", body.query, body.max_papers, source_mode)
    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(
        _event_generator(query_raw=body.query, max_papers_raw=body.max_papers, source_mode_raw=source_mode),
        media_type="text/event-stream",
        headers=headers,
    )
