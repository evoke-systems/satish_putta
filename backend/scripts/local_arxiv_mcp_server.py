from __future__ import annotations

from typing import Any

import arxiv
from fastmcp import FastMCP

mcp = FastMCP("local-arxiv")


def _safe_max(value: int) -> int:
    return max(1, min(int(value or 5), 10))


def _paper_to_dict(paper: Any) -> dict[str, Any]:
    return {
        "title": paper.title,
        "authors": [a.name for a in paper.authors][:5],
        "summary": (paper.summary or "").strip(),
        "published": str(paper.published.date()) if paper.published else "",
        "pdf_url": paper.pdf_url or "",
        "url": getattr(paper, "entry_id", "") or paper.pdf_url or "",
    }


@mcp.tool
def search_papers(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    safe_max = _safe_max(max_results)
    search = arxiv.Search(
        query=query,
        max_results=safe_max,
        sort_by=arxiv.SortCriterion.Relevance,
    )
    return [_paper_to_dict(p) for p in search.results()]


@mcp.tool
def get_paper_data(query: str, max_results: int = 1) -> dict[str, Any]:
    items = search_papers(query=query, max_results=_safe_max(max_results))
    return items[0] if items else {}


@mcp.tool
def get_full_paper_text(query: str, max_results: int = 1) -> str:
    paper = get_paper_data(query=query, max_results=max_results)
    if not paper:
        return ""
    return str(paper.get("summary", ""))


@mcp.tool
def list_categories() -> list[str]:
    return [
        "cs.AI",
        "cs.CL",
        "cs.LG",
        "cs.CV",
        "cs.IR",
        "stat.ML",
    ]


@mcp.tool
def update_categories(categories: list[str]) -> dict[str, Any]:
    cleaned = [str(c).strip() for c in categories if str(c).strip()]
    return {"categories": cleaned}


if __name__ == "__main__":
    mcp.run()
