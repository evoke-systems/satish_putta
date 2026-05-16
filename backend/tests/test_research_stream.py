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
    class DummyPaper:
        def __init__(self, title: str):
            self.title = title
            self.authors = ["Author A"]
            self.summary = "Test summary"
            self.published = "2026-01-01T00:00:00"
            self.pdf_url = "https://arxiv.org/pdf/0000.00000"

    async def fake_search(_query: str, max_results: int):
        return [DummyPaper(f"Paper {i + 1}") for i in range(max_results)]

    monkeypatch.setattr(research_agent, "_search_arxiv", fake_search)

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
    assert "ainvoke(" not in source
