from __future__ import annotations

import asyncio
import logging
import time

import arxiv


logger = logging.getLogger(__name__)


def fetch_papers(query: str, max_results: int = 5) -> list[dict[str, str | list[str]]]:
    safe_max = max(1, min(max_results, 10))
    logger.info("[ARXIV] Searching query='%s' max=%s", query, safe_max)

    for attempt in range(1, 4):
        try:
            search = arxiv.Search(
                query=query,
                max_results=safe_max,
                sort_by=arxiv.SortCriterion.Relevance,
            )

            # Rate limit protection before reading results.
            time.sleep(3)

            papers: list[dict[str, str | list[str]]] = []
            for i, paper in enumerate(search.results(), 1):
                logger.info("[ARXIV] Fetched paper %s: %s...", i, paper.title[:50])
                papers.append(
                    {
                        "title": paper.title,
                        "authors": [a.name for a in paper.authors][:3],
                        "summary": (paper.summary or "")[:300],
                        "published": str(paper.published.date()) if paper.published else "",
                        "pdf_url": paper.pdf_url or "",
                    }
                )
                # Small delay between items to reduce 429 pressure.
                time.sleep(1)

            logger.info("[ARXIV] Total papers fetched: %s", len(papers))
            return papers
        except arxiv.HTTPError as exc:
            logger.warning("[ARXIV] HTTP error attempt=%s/3 message=%s", attempt, str(exc))
            if attempt < 3:
                time.sleep(3 * attempt)
                continue
            return []
        except Exception as exc:
            logger.exception("[ARXIV] Unexpected error attempt=%s/3 message=%s", attempt, str(exc))
            if attempt < 3:
                time.sleep(2 * attempt)
                continue
            return []

    return []


def generate_digest(papers: list[dict[str, str | list[str]]], query: str) -> str:
    logger.info("[DIGEST] Generating from %s papers", len(papers))

    digest = f"# Research Digest: {query}\n\n"
    digest += f"## Papers Found: {len(papers)}\n\n"

    for i, p in enumerate(papers, 1):
        authors = p.get("authors", [])
        digest += f"### {i}. {p.get('title', 'Untitled')}\n"
        digest += f"**Authors:** {', '.join(authors if isinstance(authors, list) else [])}\n"
        digest += f"**Published:** {p.get('published', '')}\n"
        digest += f"**Summary:** {p.get('summary', '')}\n"
        digest += f"[PDF]({p.get('pdf_url', '')})\n\n"

    logger.info("[DIGEST] Complete")
    return digest


async def run_research_digest(query: str, max_papers: int):
    logger.info("[RESEARCH_AGENT] run started mode=arxiv_only query='%s' requested_max=%s", query, max_papers)
    logger.info("[RESEARCH_AGENT] llm_calls=disabled")

    safe_max = max(1, min(max_papers, 10))
    yield {"status": "searching", "content": f"Searching arXiv for '{query}'...", "papers": []}

    papers = await asyncio.to_thread(fetch_papers, query, safe_max)
    yield {"status": "generating", "content": f"Generating digest from {len(papers)} papers...", "papers": papers}

    digest = await asyncio.to_thread(generate_digest, papers, query)
    logger.info("[RESEARCH_AGENT] digest search fetched=%s", len(papers))
    logger.info("[RESEARCH_AGENT] digest complete mode=arxiv_only query='%s' returned_papers=%s", query, len(papers))
    logger.info("[RESEARCH_AGENT] llm_calls=0")

    yield {"status": "complete", "content": digest, "papers": papers}
