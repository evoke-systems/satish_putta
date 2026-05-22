import json
import inspect

from fastapi.testclient import TestClient

from main import app
import app.agents.research_agent as research_agent


def _parse_sse_events(body_text: str) -> list[dict]:
    events: list[dict] = []
    for chunk in body_text.split("\n\n"):
        if not chunk.startswith("data: "):
            continue
        payload = chunk[6:].strip()
        if not payload:
            continue
        events.append(json.loads(payload))
    return events


def test_research_stream_emits_expected_status_flow(monkeypatch):
    def fake_fetch(_query: str, max_results: int):
        papers = []
        for i in range(max_results):
            papers.append(
                {
                    "source": "arxiv",
                    "source_label": "arXiv",
                    "title": f"Paper {i + 1}",
                    "authors": ["Author A"],
                    "summary": "Transformer benchmark results with known limitations in scaling and compute cost.",
                    "published": "2026-01-01",
                    "pdf_url": f"https://arxiv.org/pdf/2501.0000{i}",
                    "url": f"https://arxiv.org/abs/2501.0000{i}",
                }
            )
        return papers

    monkeypatch.setattr(research_agent, "fetch_papers", fake_fetch)

    client = TestClient(app)
    response = client.post(
        "/api/research/stream",
        json={"query": "attention", "max_papers": 3},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse_events(response.text)
    statuses = [event.get("status") for event in events]

    assert "searching" in statuses
    assert "analyzing" in statuses
    assert statuses[-1] == "complete"

    for event in events:
        assert isinstance(event.get("papers"), list)

    final_content = events[-1].get("content", "")
    assert "# Research Digest:" in final_content
    assert "## 1. Executive Summary" in final_content
    assert "## 2. Key Breakthroughs & Methodologies" in final_content
    assert "## 3. Comparative Analysis" in final_content
    assert "## 4. Open Challenges & Future Directions" in final_content
    assert "## 5. Bibliography" in final_content


def test_research_stream_supports_source_header():
    client = TestClient(app)
    response = client.post(
        "/api/research/stream",
        headers={"X-Research-Source": "arxiv"},
        json={"query": "vision transformer", "max_papers": 2},
    )

    assert response.status_code == 200
    events = _parse_sse_events(response.text)
    assert events
    assert all(event.get("source_mode") in {None, "arxiv", "mcp"} for event in events)


def test_research_stream_returns_error_event_on_invalid_query():
    client = TestClient(app)
    response = client.post(
        "/api/research/stream",
        json={"query": "   ", "max_papers": 3},
    )

    assert response.status_code == 200
    events = _parse_sse_events(response.text)
    assert len(events) >= 1
    assert events[0].get("status") == "error"
    assert events[0].get("error") == "query is required"
    assert events[0].get("papers") == []


def test_research_agent_has_no_llm_references():
    source = inspect.getsource(research_agent)
    assert "ChatOpenAI" not in source
    assert "from langchain_openai" not in source
