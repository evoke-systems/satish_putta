"""Research Digest Agent Service - generates arXiv research digests."""
from __future__ import annotations

import logging
from typing import Any

from app.agents.research_agent import run_research_digest

logger = logging.getLogger(__name__)


async def generate_research_digest(query: str, max_papers: int = 5, source_mode: str = "arxiv") -> dict[str, Any]:
    """
    Generate a research digest using arXiv-only agent.
    Streams results and returns final digest.
    
    Returns dict with:
    - digest: final markdown digest
    - papers: list of paper records found
    - status: 'success' or 'error'
    """
    mode = (source_mode or "arxiv").strip().lower()
    if mode not in {"arxiv", "mcp"}:
        mode = "arxiv"

    logger.info("[RESEARCH_AGENT] service init | query='%s' max_papers=%s source_mode=%s", query, max_papers, mode)
    
    all_events = []
    final_digest = ""
    papers_found = []
    
    try:
        async for event in run_research_digest(query=query, max_papers=max_papers, source_mode=mode):
            all_events.append(event)
            
            # Track papers from each event
            if "papers" in event and event["papers"]:
                papers_found = event["papers"]
            
            # Keep final content (digest)
            if event.get("status") == "complete" and "content" in event:
                final_digest = event["content"]
            
            logger.info(
                "[RESEARCH_AGENT] event received | status=%s papers=%s source_mode=%s",
                event.get("status"),
                len(event.get("papers", [])),
                event.get("source_mode", mode),
            )
        
        service_status = "success" if len(papers_found) > 0 else "degraded"
        logger.info(
            "[RESEARCH_AGENT] service complete | status=%s papers_collected=%s llm_calls=0",
            service_status,
            len(papers_found),
        )
        
        return {
            "digest": final_digest,
            "papers": papers_found,
            "status": service_status,
            "events_count": len(all_events),
            "source_mode": mode,
        }
    
    except Exception as exc:
        logger.exception("[RESEARCH_AGENT] service error | message=%s", str(exc))
        return {
            "digest": "",
            "papers": [],
            "status": "error",
            "error": str(exc),
        }
