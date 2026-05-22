"""Research API endpoint - integrates research digest with chat threads."""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.services.research_digest_agent_service import generate_research_digest
from app.services.thread_service import save_message, create_thread

router = APIRouter(prefix="/api/research", tags=["research"])
logger = logging.getLogger(__name__)


@router.post("/digest")
async def create_research_digest(
    request: Request,
    query: str,
    max_papers: int = 5,
    thread_id: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Generate a research digest and optionally save it to a thread.
    
    If thread_id is provided, saves digest as assistant message.
    Otherwise creates a new thread with the digest.
    """
    # Strip any "Search and summarize papers on:" prefix the frontend may inject,
    # collapse duplicated lines (e.g. "topic\ntopic"), and trim whitespace.
    import re as _re
    _prefix_re = _re.compile(r"(?:search\s+and\s+summarize\s+papers\s+on\s*:\s*)", _re.IGNORECASE)
    clean_query = _prefix_re.sub("", query).strip()
    # Collapse duplicated lines (same text repeated with newline separator)
    lines = [ln.strip() for ln in clean_query.splitlines() if ln.strip()]
    seen: list[str] = []
    for ln in lines:
        if ln not in seen:
            seen.append(ln)
    clean_query = " ".join(seen).strip() or clean_query

    source_mode = getattr(request.state, "research_source_mode", "arxiv")
    if source_mode not in {"arxiv", "mcp"}:
        source_mode = "arxiv"

    logger.info(
        "[RESEARCH_AGENT] api init query='%s' max_papers=%s source_mode=%s",
        clean_query,
        max_papers,
        source_mode,
    )

    # Generate digest
    result = await generate_research_digest(query=clean_query, max_papers=max_papers, source_mode=source_mode)
    
    if result["status"] == "error":
        logger.error("[RESEARCH_AGENT] api generation failed | message=%s", result.get("error"))
        raise HTTPException(status_code=500, detail=result.get("error", "Digest generation failed"))

    if result["status"] == "degraded":
        logger.warning(
            "[RESEARCH_AGENT] degraded result | query='%s' reason=arxiv_rate_limit_or_no_results",
            clean_query,
        )
    
    papers = result.get("papers", [])
    digest = result.get("digest", "")
    
    logger.info("[RESEARCH_AGENT] stream digest generated thread_id=%s papers=%s", thread_id, len(papers))
    
    # Save to thread
    if not thread_id:
        # Create new thread for research results
        new_thread = await create_thread(db, current_user.id, "Latest AI Agent Papers")
        thread_id = new_thread.id
        logger.info("[RESEARCH_AGENT] created new thread for digest | thread_id=%s", thread_id)
    
    # Save user message
    await save_message(
        db,
        thread_id,
        "user",
        clean_query,
        attachment_type="research",
    )
    
    # Save assistant digest message
    await save_message(
        db,
        thread_id,
        "assistant",
        digest,
        attachment_type="research",
    )
    
    logger.info("[RESEARCH_AGENT] stream saved assistant digest message thread_id=%s", thread_id)
    logger.info("[RESEARCH_AGENT] stream complete thread_id=%s", thread_id)
    
    return {
        "thread_id": thread_id,
        "digest": digest,
        "papers": papers,
        "papers_count": len(papers),
        "llm_calls": 0,
        "status": result.get("status", "success"),
        "source_mode": result.get("source_mode", source_mode),
    }
