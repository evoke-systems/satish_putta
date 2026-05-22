import { useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

const BASE = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000/api";

function splitSseEvents(buffer: string): { events: string[]; rest: string } {
  const events: string[] = [];
  let rest = buffer;
  while (true) {
    const idx = rest.indexOf("\n\n");
    if (idx === -1) break;
    const chunk = rest.slice(0, idx);
    rest = rest.slice(idx + 2);
    events.push(chunk);
  }
  return { events, rest };
}

function parseSseData(block: string): Record<string, unknown> | null {
  const dataLines = block
    .split("\n")
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trim());
  if (dataLines.length === 0) return null;
  const payload = dataLines.join("\n");
  try {
    return JSON.parse(payload) as Record<string, unknown>;
  } catch {
    return null;
  }
}

type PaperPreview = {
  title: string;
  authors: string[];
  summary: string;
  published: string;
  pdf_url: string;
};

function normalizePapers(value: unknown): PaperPreview[] {
  if (!Array.isArray(value)) return [];
  return value
    .map((item) => {
      if (!item || typeof item !== "object") return null;
      const record = item as Record<string, unknown>;
      return {
        title: typeof record.title === "string" ? record.title : "Untitled",
        authors: Array.isArray(record.authors) ? record.authors.map((a) => String(a)) : [],
        summary: typeof record.summary === "string" ? record.summary : "",
        published: typeof record.published === "string" ? record.published : "",
        pdf_url: typeof record.pdf_url === "string" ? record.pdf_url : "",
      };
    })
    .filter((paper): paper is PaperPreview => Boolean(paper));
}

export default function ResearchDigest() {
  const streamRef = useRef<EventSource | null>(null);
  const [query, setQuery] = useState("");
  const [maxPapers, setMaxPapers] = useState(5);
  const [sourceMode, setSourceMode] = useState<"arxiv" | "mcp">(
    () => (localStorage.getItem("research_source_mode") === "mcp" ? "mcp" : "arxiv")
  );
  const [isRunning, setIsRunning] = useState(false);
  const [status, setStatus] = useState("idle");
  const [papersFound, setPapersFound] = useState(0);
  const [papers, setPapers] = useState<PaperPreview[]>([]);
  const [logLines, setLogLines] = useState<string[]>([]);
  const [digest, setDigest] = useState("");
  const [streamingDigest, setStreamingDigest] = useState("");
  const [error, setError] = useState("");
  const [degradedWarning, setDegradedWarning] = useState("");
  const [connectionState, setConnectionState] = useState<"idle" | "connecting" | "open" | "closed" | "error">("idle");

  useEffect(() => {
    return () => {
      if (streamRef.current) {
        streamRef.current.close();
        streamRef.current = null;
      }
    };
  }, []);

  const progressLabel = useMemo(() => {
    if (status === "searching") return "Searching papers";
    if (status === "analyzing") return "Analyzing evidence";
    if (status === "complete") return "Complete";
    if (status === "error") return "Error";
    return "Idle";
  }, [status]);

  useEffect(() => {
    localStorage.setItem("research_source_mode", sourceMode);
  }, [sourceMode]);

  function handleEventPayload(payload: Record<string, unknown>) {
    const nextPapers = normalizePapers(payload.papers);
    if (nextPapers.length > 0 || Array.isArray(payload.papers)) {
      setPapers(nextPapers);
      setPapersFound(nextPapers.length);
    }

    if (typeof payload.status === "string") {
      setStatus(payload.status);
    }

    if (payload.status === "degraded") {
      setDegradedWarning("arXiv is temporarily rate-limiting or returned no results. Try again in 30-90 seconds.");
    }

    if (payload.status === "error") {
      const errMsg = typeof payload.error === "string" ? payload.error : "Unknown research error";
      setError(errMsg);
      setStatus("error");
      setConnectionState("error");
      setIsRunning(false);
      return;
    }

    if (typeof payload.content === "string" && payload.content.trim()) {
      const normalized = payload.content.toLowerCase();
      if (
        normalized.includes("rate limit")
        || normalized.includes("http 429")
        || normalized.includes("no papers could be retrieved from arxiv")
      ) {
        setDegradedWarning("arXiv is temporarily rate-limiting this request (HTTP 429). Try again in 30-90 seconds or lower max papers.");
      }
      setLogLines((prev) => [...prev, payload.content as string]);
      setStreamingDigest((prev) => (prev ? `${prev}\n\n${payload.content}` : String(payload.content)));
    }

    if (payload.status === "complete") {
      setDigest(typeof payload.content === "string" ? payload.content : "");
      setConnectionState("closed");
      setIsRunning(false);
      if (streamRef.current) {
        streamRef.current.close();
        streamRef.current = null;
      }
    }
  }

  async function runPostStreamFallback() {
    const response = await fetch(`${BASE}/research/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Research-Source": sourceMode,
      },
      body: JSON.stringify({ query: query.trim(), max_papers: maxPapers }),
    });

    if (!response.ok || !response.body) {
      const body = await response.text().catch(() => "");
      throw new Error(body || `HTTP ${response.status}`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        if (connectionState !== "error") setConnectionState("closed");
        break;
      }

      buffer += decoder.decode(value, { stream: true });
      const { events, rest } = splitSseEvents(buffer);
      buffer = rest;

      for (const rawEvent of events) {
        const payload = parseSseData(rawEvent);
        if (!payload) continue;
        handleEventPayload(payload);
      }
    }
  }

  async function handleResearch() {
    if (!query.trim() || isRunning) return;
    setIsRunning(true);
    setStatus("searching");
    setConnectionState("connecting");
    setPapersFound(0);
    setPapers([]);
    setLogLines([]);
    setDigest("");
    setStreamingDigest("");
    setError("");
    setDegradedWarning("");

    try {
      if (streamRef.current) {
        streamRef.current.close();
        streamRef.current = null;
      }

      const qs = new URLSearchParams({
        query: query.trim(),
        max_papers: String(maxPapers),
        source_mode: sourceMode,
      }).toString();
      const es = new EventSource(`${BASE}/research/stream?${qs}`, { withCredentials: true });
      streamRef.current = es;

      let gotAnyEvent = false;
      const handshakeTimer = window.setTimeout(async () => {
        if (gotAnyEvent || !isRunning) return;
        es.close();
        streamRef.current = null;
        setConnectionState("connecting");
        await runPostStreamFallback();
      }, 1500);

      es.onopen = () => {
        setConnectionState("open");
      };

      es.onmessage = (event) => {
        gotAnyEvent = true;
        window.clearTimeout(handshakeTimer);
        try {
          const payload = JSON.parse(event.data) as Record<string, unknown>;
          handleEventPayload(payload);
        } catch {
          // ignore malformed chunk
        }
      };

      es.onerror = async () => {
        window.clearTimeout(handshakeTimer);
        es.close();
        streamRef.current = null;
        if (!gotAnyEvent) {
          try {
            setConnectionState("connecting");
            await runPostStreamFallback();
          } catch (fallbackErr) {
            setStatus("error");
            setConnectionState("error");
            setError(fallbackErr instanceof Error ? fallbackErr.message : String(fallbackErr));
            setIsRunning(false);
          }
          return;
        }
        if (status !== "complete") {
          setConnectionState("closed");
          setIsRunning(false);
        }
      };
    } catch (err) {
      setStatus("error");
      setConnectionState("error");
      setError(err instanceof Error ? err.message : String(err));
      setIsRunning(false);
    }
  }

  const progressWidth =
    status === "searching"
      ? "w-1/3"
      : status === "analyzing"
        ? "w-2/3"
        : status === "complete"
          ? "w-full"
          : "w-0";

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <div className="mx-auto max-w-5xl px-4 py-8 space-y-6">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-6">
          <h1 className="text-2xl font-semibold">Research Digest Agent</h1>
          <p className="mt-2 text-sm text-slate-400">
            Search from arXiv or MCP tools, analyze evidence, and stream a structured digest in real time.
          </p>

          <div className="mt-5 grid gap-3 md:grid-cols-[1fr_180px_150px_140px]">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="e.g. transformer attention mechanisms"
              className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:outline-none"
            />
            <div className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2">
              <div className="mb-1 flex items-center justify-between text-xs text-slate-400">
                <span>max_papers</span>
                <span>{maxPapers}</span>
              </div>
              <input
                type="range"
                min={1}
                max={12}
                step={1}
                value={maxPapers}
                onChange={(e) => setMaxPapers(Number(e.target.value))}
                className="w-full"
              />
            </div>
            <select
              value={sourceMode}
              onChange={(e) => setSourceMode(e.target.value as "arxiv" | "mcp")}
              className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="arxiv">Source: arXiv</option>
              <option value="mcp">Source: MCP</option>
            </select>
            <button
              onClick={handleResearch}
              disabled={isRunning || !query.trim()}
              className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-indigo-500 disabled:opacity-50"
            >
              {isRunning ? "Streaming..." : "Submit"}
            </button>
          </div>

          <div className="mt-4 h-2 rounded-full bg-slate-800 overflow-hidden">
            <div className={`h-full bg-indigo-500 transition-all duration-500 ${progressWidth}`} />
          </div>
        </div>

        <div className="grid gap-6 md:grid-cols-3">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
            <p className="text-xs uppercase tracking-wide text-slate-400">Status</p>
            <div className="mt-2 flex items-center gap-2 text-sm text-slate-100">
              <span className={`inline-block h-2.5 w-2.5 rounded-full ${isRunning ? "animate-pulse bg-indigo-400" : status === "complete" ? "bg-emerald-400" : status === "error" ? "bg-red-400" : "bg-slate-500"}`} />
              <span>{progressLabel}</span>
            </div>
            <p className="mt-1 text-xs text-slate-400">Connection: {connectionState}</p>
            <p className="mt-1 text-xs text-slate-400">Source: {sourceMode.toUpperCase()}</p>
            <p className="mt-4 text-xs uppercase tracking-wide text-slate-400">Papers Found</p>
            <p className="mt-2 text-lg font-semibold text-emerald-300">{papersFound}</p>
            {error && <p className="mt-4 text-sm text-red-300">{error}</p>}
            {degradedWarning && <p className="mt-4 text-sm text-amber-300">{degradedWarning}</p>}
          </div>

          <div className="md:col-span-2 rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
            <p className="text-xs uppercase tracking-wide text-slate-400">Live Progress</p>
            <div className="mt-3 max-h-64 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-sm text-slate-200 space-y-2">
              {logLines.length === 0 && <p className="text-slate-500">No events yet.</p>}
              {logLines.map((line, index) => (
                <p key={`${index}-${line.slice(0, 20)}`} className="whitespace-pre-wrap">{line}</p>
              ))}
            </div>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <p className="text-xs uppercase tracking-wide text-slate-400">Paper Preview</p>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            {papers.length === 0 ? (
              <p className="text-sm text-slate-500">Paper cards will appear here while streaming.</p>
            ) : (
              papers.slice(0, 6).map((paper, index) => (
                <article key={`${paper.title}-${index}`} className="rounded-xl border border-slate-700 bg-slate-950/60 p-3 transition-all duration-300 hover:border-indigo-500/50 hover:-translate-y-0.5">
                  <h3 className="text-sm font-semibold text-slate-100 leading-6">{paper.title}</h3>
                  <p className="mt-1 text-xs text-slate-400">
                    {paper.authors.slice(0, 4).join(", ") || "Unknown authors"}
                    {paper.published ? ` • ${paper.published.slice(0, 10)}` : ""}
                  </p>
                  <p className="mt-2 text-xs leading-5 text-slate-300 line-clamp-4">{paper.summary || "No summary available."}</p>
                  {paper.pdf_url && (
                    <a
                      href={paper.pdf_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mt-3 inline-block text-xs text-indigo-300 underline hover:text-indigo-200"
                    >
                      Open PDF
                    </a>
                  )}
                </article>
              ))
            )}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <p className="text-xs uppercase tracking-wide text-slate-400">Structured Digest</p>
          <div className="mt-3 prose prose-invert max-w-none prose-headings:text-slate-100 prose-p:text-slate-200 prose-li:text-slate-200">
            {(digest || streamingDigest) ? (
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{digest || streamingDigest}</ReactMarkdown>
            ) : (
              <p className="text-slate-500">Final digest will appear here when complete.</p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
