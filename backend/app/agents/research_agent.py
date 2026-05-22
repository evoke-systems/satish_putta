from __future__ import annotations

import asyncio
import ast
import json
import logging
import re
import time
from typing import Any
from urllib.parse import urlparse

import arxiv

from app.ai.mcp_toolkit import AMZURMCPToolkit

logger = logging.getLogger(__name__)


def _safe_text(value: Any) -> str:
    return str(value or "").strip()


def _build_query_candidates(query: str) -> list[str]:
    base = query.strip()
    candidates = [
        base,
        f"{base} survey",
        f"{base} benchmark",
        f"{base} methodology",
        f"{base} limitations",
    ]
    seen: set[str] = set()
    ordered: list[str] = []
    for candidate in candidates:
        normalized = candidate.lower().strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        ordered.append(candidate)
    return ordered


def _dedupe_papers(papers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    for paper in papers:
        title = _safe_text(paper.get("title")).lower()
        if not title or title in seen_titles:
            continue
        seen_titles.add(title)
        unique.append(paper)
    return unique


def search_arxiv(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    """Manual arXiv integration tool using the arxiv Python client."""
    safe_max = max(1, min(max_results, 10))
    logger.info("[ARXIV_TOOL] query='%s' max=%s", query, safe_max)

    search = arxiv.Search(
        query=query,
        max_results=safe_max,
        sort_by=arxiv.SortCriterion.Relevance,
    )

    papers: list[dict[str, Any]] = []
    for paper in search.results():
        papers.append(
            {
                "source": "arxiv",
                "source_label": "arXiv",
                "title": paper.title,
                "authors": [a.name for a in paper.authors][:3],
                "summary": (paper.summary or "")[:300],
                "published": str(paper.published.date()) if paper.published else "",
                "pdf_url": paper.pdf_url or "",
                "url": getattr(paper, "entry_id", "") or paper.pdf_url or "",
            }
        )

    return papers


tools = [search_arxiv]


def fetch_papers_autonomous(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    target = max(1, min(max_results, 10))
    per_query_max = min(4, target)
    gathered: list[dict[str, Any]] = []

    for candidate in _build_query_candidates(query):
        if len(gathered) >= target:
            break
        papers = fetch_papers(candidate, per_query_max)
        if papers:
            gathered.extend(papers)
            gathered = _dedupe_papers(gathered)

    return gathered[:target]


def fetch_papers(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    safe_max = max(1, min(max_results, 10))
    logger.info("[ARXIV] Searching query='%s' max=%s", query, safe_max)

    for attempt in range(1, 4):
        try:
            # Rate limit protection before reading results.
            time.sleep(3)

            papers = search_arxiv(query, safe_max)
            for i, paper in enumerate(papers, 1):
                logger.info("[ARXIV] Fetched paper %s: %s...", i, _safe_text(paper.get("title"))[:50])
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


def _extract_text_from_mcp_result(result: Any) -> str:
    if result is None:
        return ""
    if isinstance(result, str):
        return result
    if isinstance(result, list):
        parts: list[str] = []
        for item in result:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text") or item.get("content")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(part for part in parts if part)
    if isinstance(result, dict):
        for key in ("text", "content", "result", "output"):
            value = result.get(key)
            if isinstance(value, str):
                return value
            if isinstance(value, list):
                joined = _extract_text_from_mcp_result(value)
                if joined:
                    return joined
    return str(result)


def _normalize_mcp_paper(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None

    title = _safe_text(item.get("title") or item.get("name"))
    summary = _safe_text(item.get("summary") or item.get("abstract") or item.get("content"))
    if not title and not summary:
        return None

    authors_raw = item.get("authors")
    if isinstance(authors_raw, list):
        authors = [str(a).strip() for a in authors_raw if str(a).strip()]
    elif isinstance(authors_raw, str) and authors_raw.strip():
        authors = [authors_raw.strip()]
    else:
        authors = ["Unknown authors"]

    url = _safe_text(item.get("url") or item.get("entry_id"))
    pdf_url = _safe_text(item.get("pdf_url") or item.get("pdf"))
    published = _safe_text(item.get("published") or item.get("date"))

    if not url and pdf_url:
        url = pdf_url

    return {
        "source": "mcp",
        "source_label": "MCP",
        "title": title or "Untitled",
        "authors": authors,
        "summary": summary or "No abstract summary available.",
        "published": published,
        "pdf_url": pdf_url,
        "url": url,
    }


def _parse_structured_mcp_payload(payload: Any, max_results: int) -> list[dict[str, Any]]:
    if payload is None:
        return []

    # Direct list of papers.
    if isinstance(payload, list):
        papers: list[dict[str, Any]] = []
        for item in payload:
            normalized = _normalize_mcp_paper(item)
            if normalized:
                papers.append(normalized)
            if len(papers) >= max_results:
                break
        return papers

    # Wrapped dict payloads.
    if isinstance(payload, dict):
        for key in ("papers", "results", "items", "data"):
            if key in payload:
                nested = _parse_structured_mcp_payload(payload.get(key), max_results)
                if nested:
                    return nested
        normalized = _normalize_mcp_paper(payload)
        return [normalized] if normalized else []

    return []


def _coerce_to_python_payload(raw: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str):
        return raw

    text = raw.strip()
    if not text:
        return raw

    # Try JSON first.
    try:
        return json.loads(text)
    except Exception:
        pass

    # Fall back to Python literal representation.
    try:
        return ast.literal_eval(text)
    except Exception:
        return raw


def fetch_papers_mcp(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    safe_max = max(1, min(max_results, 10))
    logger.info("[MCP] Searching query='%s' max=%s", query, safe_max)

    toolkit = AMZURMCPToolkit()
    tools = toolkit.get_tools()
    if not tools:
        logger.warning("[MCP] No tools available")
        return []

    fetch_tool = None
    for tool in tools:
        name = getattr(tool, "name", "").lower()
        if any(token in name for token in ["paper", "arxiv", "research", "search"]):
            fetch_tool = tool
            break

    if fetch_tool is None:
        fetch_tool = tools[0]

    try:
        if hasattr(fetch_tool, "ainvoke"):
            raw = asyncio.run(
                asyncio.wait_for(
                    fetch_tool.ainvoke({"query": query, "max_results": safe_max}),
                    timeout=30,
                )
            )
        elif hasattr(fetch_tool, "invoke"):
            raw = fetch_tool.invoke({"query": query, "max_results": safe_max})
        else:
            raw = fetch_tool({"query": query, "max_results": safe_max})
    except Exception as exc:
        logger.warning("[MCP] Tool execution failed; using arXiv fallback. reason=%s", str(exc))
        fallback = search_arxiv(query, safe_max)
        normalized_fallback: list[dict[str, Any]] = []
        for i, paper in enumerate(fallback, 1):
            normalized = {
                **paper,
                "source": "mcp",
                "source_label": "MCP",
            }
            normalized_fallback.append(normalized)
            logger.info(
                "[MCP] Fallback paper %s: %s | link=%s",
                i,
                _safe_text(normalized.get("title"))[:80],
                _safe_text(normalized.get("url") or normalized.get("pdf_url") or "N/A"),
            )
        logger.info("[MCP] Fallback total papers fetched: %s", len(normalized_fallback))
        return normalized_fallback

    # Prefer structured paper payloads from MCP tools.
    parsed_raw = _coerce_to_python_payload(raw)
    structured = _parse_structured_mcp_payload(parsed_raw, safe_max)

    if not structured:
        extracted_text = _extract_text_from_mcp_result(raw)
        parsed_text = _coerce_to_python_payload(extracted_text)
        structured = _parse_structured_mcp_payload(parsed_text, safe_max)

    if structured:
        structured = _dedupe_papers(structured)[:safe_max]
        for i, paper in enumerate(structured, 1):
            logger.info(
                "[MCP] Fetched paper %s: %s | link=%s",
                i,
                _safe_text(paper.get("title"))[:80],
                _safe_text(paper.get("url") or paper.get("pdf_url") or "N/A"),
            )
        logger.info("[MCP] Total structured papers fetched: %s", len(structured))
        return structured

    text = _extract_text_from_mcp_result(raw)
    if not text.strip():
        return []

    snippets = [segment.strip() for segment in text.split("\n\n") if segment.strip()]
    papers: list[dict[str, Any]] = []
    for snippet in snippets[:safe_max]:
        first_line = snippet.splitlines()[0] if snippet.splitlines() else "MCP Result"
        papers.append(
            {
                "source": "mcp",
                "source_label": "MCP",
                "title": first_line[:180],
                "authors": ["MCP Tool"],
                "summary": snippet[:800],
                "published": "",
                "pdf_url": "",
                "url": "",
            }
        )

    for i, paper in enumerate(papers, 1):
        logger.info("[MCP] Fetched paper %s (fallback): %s", i, _safe_text(paper.get("title"))[:80])

    logger.info("[MCP] Total paper-like entries fetched: %s", len(papers))
    return papers


def _extract_arxiv_id(link: str) -> str:
    text = _safe_text(link)
    if not text:
        return "N/A"

    match = re.search(r"(\d{4}\.\d{4,5})(v\d+)?", text)
    if match:
        return match.group(1)

    parsed = urlparse(text)
    tail = parsed.path.rsplit("/", 1)[-1]
    return tail or "N/A"


def _infer_methodology(summary: str) -> str:
    s = summary.lower()
    if any(token in s for token in ["transformer", "attention", "llm", "language model"]):
        return "Transformer/LLM Architectures"
    if any(token in s for token in ["diffusion", "generative", "synthesis"]):
        return "Generative Modeling"
    if any(token in s for token in ["benchmark", "evaluation", "metric", "ablation"]):
        return "Evaluation and Benchmarking"
    if any(token in s for token in ["retrieval", "rag", "knowledge", "index"]):
        return "Retrieval-Augmented Methods"
    if any(token in s for token in ["reinforcement", "rl", "policy", "reward"]):
        return "Reinforcement Learning"
    return "General Methodology"


def _infer_limitation(summary: str) -> str:
    s = summary.lower()
    if any(token in s for token in ["limited", "small-scale", "narrow", "restricted"]):
        return "Potentially limited evaluation scope"
    if any(token in s for token in ["compute", "expensive", "cost", "latency"]):
        return "High compute/cost requirements"
    if any(token in s for token in ["bias", "fairness", "safety", "risk"]):
        return "Open safety and robustness concerns"
    return "Needs broader real-world validation"


def _infer_relevance(summary: str, query: str) -> str:
    query_terms = {term for term in re.findall(r"[a-zA-Z]{4,}", query.lower())}
    summary_terms = {term for term in re.findall(r"[a-zA-Z]{4,}", summary.lower())}
    overlap = len(query_terms.intersection(summary_terms))
    if overlap >= 4:
        return "High"
    if overlap >= 2:
        return "Medium"
    return "Contextual"


def _group_by_methodology(papers: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for paper in papers:
        methodology = _infer_methodology(_safe_text(paper.get("summary")))
        grouped.setdefault(methodology, []).append(paper)
    return grouped


def generate_digest(papers: list[dict[str, Any]], query: str, source_mode: str = "arxiv") -> str:
    logger.info("[DIGEST] Generating from %s papers", len(papers))

    ordered = _dedupe_papers(papers)
    digest = f"# research: {query}\n\n"

    digest += "## Executive Summary\n"
    if ordered:
        digest += (
            f"Research in {query} is advancing rapidly with {len(ordered)} recent paper updates "
            f"from {source_mode.upper()} search.\n\n"
        )
    else:
        digest += "No paper updates were found for this query in the current run.\n\n"

    digest += "## Key Papers\n\n"
    if ordered:
        for i, paper in enumerate(ordered, 1):
            title = _safe_text(paper.get("title")) or "Untitled"
            summary = _safe_text(paper.get("summary")) or "No summary available."
            authors = paper.get("authors")
            author_text = ", ".join(authors) if isinstance(authors, list) and authors else "Unknown authors"
            published = _safe_text(paper.get("published")) or "Unknown"
            link = _safe_text(paper.get("url") or paper.get("pdf_url"))

            digest += f"### {i}. {title}\n"
            digest += f"Authors: {author_text}  \n"
            digest += f"Published: {published}  \n"
            digest += f"Summary: {summary}  \n"
            if link:
                digest += f"Link: [{link}]({link})\n\n"
            else:
                digest += "Link: N/A\n\n"

            logger.info(
                "[RESEARCH_NEWS] %s. %s | link=%s | summary=%s",
                i,
                title[:120],
                link or "N/A",
                summary[:180],
            )
    else:
        digest += "No key paper updates available.\n"

    logger.info("[DIGEST] Complete")
    return digest


async def run_research_digest(query: str, max_papers: int, source_mode: str = "arxiv"):
    mode = (source_mode or "arxiv").strip().lower()
    if mode not in {"arxiv", "mcp"}:
        mode = "arxiv"

    logger.info("[RESEARCH_AGENT] run started mode=%s query='%s' requested_max=%s", mode, query, max_papers)
    logger.info("[RESEARCH_AGENT] llm_calls=disabled")

    safe_max = max(1, min(max_papers, 10))
    start_msg = "Searching arXiv" if mode == "arxiv" else "Searching MCP tools"
    yield {"status": "searching", "content": f"{start_msg} for '{query}'...", "papers": [], "source_mode": mode}

    if mode == "mcp":
        papers = await asyncio.to_thread(fetch_papers_mcp, query, safe_max)
    else:
        papers = []
        for candidate in _build_query_candidates(query):
            if len(papers) >= safe_max:
                break
            yield {
                "status": "searching",
                "content": f"Searching arXiv for {candidate}...",
                "papers": papers,
                "source_mode": mode,
            }
            found = await asyncio.to_thread(fetch_papers, candidate, min(4, safe_max))
            if found:
                papers.extend(found)
                papers = _dedupe_papers(papers)
        papers = papers[:safe_max]

    yield {
        "status": "analyzing",
        "content": f"Analyzing {len(papers)} papers from {mode.upper()}...",
        "papers": papers,
        "source_mode": mode,
    }

    digest = await asyncio.to_thread(generate_digest, papers, query, mode)
    logger.info("[RESEARCH_AGENT] digest search fetched=%s source_mode=%s", len(papers), mode)
    logger.info("[RESEARCH_AGENT] digest complete mode=%s query='%s' returned_papers=%s", mode, query, len(papers))
    logger.info("[RESEARCH_AGENT] llm_calls=0")

    yield {"status": "complete", "content": digest, "papers": papers, "source_mode": mode}
