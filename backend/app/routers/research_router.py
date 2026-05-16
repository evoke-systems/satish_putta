from __future__ import annotations

import json
import logging
import asyncio

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.agents.research_agent import fetch_papers, generate_digest

router = APIRouter(prefix="/api/research", tags=["research"])
logger = logging.getLogger(__name__)


class ResearchStreamRequest(BaseModel):
    query: str
    max_papers: int = 5


def _to_sse(data: dict) -> str:
    return f"data: {json.dumps(data, ensure_ascii=True)}\n\n"


async def _event_generator(query_raw: str, max_papers_raw: int):
    try:
        query = query_raw.strip()
        if not query:
            logger.warning("[RESEARCH_AGENT] rejected request | reason=empty_query")
            yield _to_sse({"status": "error", "error": "query is required", "papers": []})
            return

        max_papers = max(1, min(max_papers_raw, 10))
        logger.info(
            "[RESEARCH_AGENT] stream start mode=arxiv_only query='%s' max_papers=%s",
            query,
            max_papers,
        )

        yield _to_sse({"status": "searching"})
        papers = await asyncio.to_thread(fetch_papers, query, max_papers)
        yield _to_sse({"status": "generating", "papers": len(papers), "papers_data": papers})

        digest = await asyncio.to_thread(generate_digest, papers, query)
        yield _to_sse({"status": "complete", "content": digest, "papers": papers})

        logger.info("[RESEARCH_AGENT] stream complete query='%s'", query)
    except Exception as exc:
        logger.exception("[RESEARCH_AGENT] stream error | message=%s", str(exc))
        yield _to_sse({"status": "error", "error": str(exc), "papers": []})


@router.get("/stream")
async def stream_research_digest_get(
    query: str = Query(..., min_length=1),
    max_papers: int = Query(5, ge=1, le=12),
):
    logger.info("[RESEARCH_AGENT] GET /stream endpoint called | query='%s' max_papers=%s", query, max_papers)
    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(_event_generator(query_raw=query, max_papers_raw=max_papers), media_type="text/event-stream", headers=headers)


@router.post("/stream")
async def stream_research_digest_post(body: ResearchStreamRequest):
    logger.info("[RESEARCH_AGENT] POST /stream endpoint called | query='%s' max_papers=%s", body.query, body.max_papers)
    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(_event_generator(query_raw=body.query, max_papers_raw=body.max_papers), media_type="text/event-stream", headers=headers)
