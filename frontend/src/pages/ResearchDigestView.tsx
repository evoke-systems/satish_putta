import React, { useState, useRef } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Search, Loader2, BookOpen } from "lucide-react";

const BASE = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000/api";

type ResearchEvent = {
  status?: string;
  content?: string;
  error?: string;
};

type HistoryItem = {
  query: string;
  time: string;
};

function parseSseBlock(block: string): ResearchEvent | null {
  const dataLines = block
    .split("\n")
    .filter((l) => l.startsWith("data:"))
    .map((l) => l.slice(5).trim());
  if (dataLines.length === 0) return null;
  try {
    return JSON.parse(dataLines.join("")) as ResearchEvent;
  } catch {
    return null;
  }
}

export default function ResearchDigestView() {
  const [query, setQuery] = useState("");
  const [digest, setDigest] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [activeQuery, setActiveQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const runSearch = async (searchQuery: string) => {
    if (!searchQuery.trim() || isLoading) return;

    const trimmed = searchQuery.trim();
    setDigest("");
    setStatusMsg("Searching...");
    setIsLoading(true);
    setActiveQuery(trimmed);
    setQuery(trimmed);

    const now = new Date();
    const timeLabel = now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    setHistory((prev) => [
      { query: trimmed, time: timeLabel },
      ...prev.filter((h) => h.query !== trimmed),
    ]);

    try {
      const response = await fetch(`${BASE}/research/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: trimmed, max_papers: 6 }),
      });

      if (!response.ok || !response.body) {
        const text = await response.text().catch(() => "");
        throw new Error(text || `HTTP ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let idx: number;
        while ((idx = buffer.indexOf("\n\n")) !== -1) {
          const block = buffer.slice(0, idx);
          buffer = buffer.slice(idx + 2);
          const event = parseSseBlock(block);
          if (!event) continue;

          if (event.status === "error") {
            setStatusMsg(event.error || "An error occurred.");
          } else if (event.status === "searching" || event.status === "analyzing") {
            setStatusMsg(event.content || "Processing...");
          } else if (event.status === "complete") {
            setStatusMsg("");
            setDigest(event.content || "");
          }
        }
      }
    } catch {
      setStatusMsg("Research failed. Please try again.");
    } finally {
      setIsLoading(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    runSearch(query);
  };

  return (
    <div className="flex h-screen bg-slate-950 text-slate-100 font-sans">
      {/* Sidebar */}
      <aside className="w-60 shrink-0 bg-slate-900 border-r border-slate-800 flex flex-col">
        <div className="flex items-center gap-2 px-4 py-5 border-b border-slate-800">
          <BookOpen className="w-5 h-5 text-indigo-400 shrink-0" />
          <span className="font-semibold text-sm tracking-tight">Research Digest</span>
        </div>

        <div className="flex-1 overflow-y-auto p-3">
          <p className="text-[10px] font-semibold uppercase tracking-widest text-slate-500 px-2 mb-2">
            History
          </p>
          {history.length === 0 ? (
            <p className="text-xs text-slate-600 italic px-2">No searches yet</p>
          ) : (
            <ul className="space-y-1">
              {history.map((item, i) => (
                <li key={i}>
                  <button
                    type="button"
                    onClick={() => runSearch(item.query)}
                    className={`w-full text-left px-3 py-2 rounded-lg text-sm transition-colors ${
                      activeQuery === item.query
                        ? "bg-indigo-600/25 text-indigo-200 border border-indigo-500/40"
                        : "text-slate-300 hover:bg-slate-800"
                    }`}
                  >
                    <div className="truncate leading-snug">{item.query}</div>
                    <div className="text-[10px] text-slate-500 mt-0.5">{item.time}</div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </aside>

      {/* Main panel */}
      <div className="flex flex-col flex-1 min-w-0">
        {/* Top search bar */}
        <header className="flex items-center justify-end gap-3 px-6 py-3 border-b border-slate-800 bg-slate-950/80 backdrop-blur-sm shrink-0">
          <form onSubmit={handleSubmit} className="flex items-center gap-2 w-full max-w-xl">
            <input
              ref={inputRef}
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="What is Machine learning..."
              disabled={isLoading}
              className="flex-1 bg-slate-800 border border-slate-700 rounded-lg px-4 py-2 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-transparent transition"
            />
            <button
              type="submit"
              disabled={isLoading || !query.trim()}
              className="flex items-center gap-2 bg-indigo-600 hover:bg-indigo-700 disabled:bg-indigo-900 disabled:text-indigo-400 text-white px-5 py-2 rounded-lg text-sm font-semibold transition-colors"
            >
              {isLoading ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Search className="w-4 h-4" />
              )}
              Research
            </button>
          </form>
        </header>

        {/* Content area */}
        <div className="flex-1 overflow-y-auto px-6 py-6">
          {/* Status indicator */}
          {statusMsg && (
            <div className="flex items-center gap-3 mb-5 text-indigo-300 text-sm">
              <Loader2 className="w-4 h-4 animate-spin shrink-0" />
              <span>{statusMsg}</span>
            </div>
          )}

          {/* Empty state */}
          {!digest && !isLoading && !statusMsg && (
            <div className="flex flex-col items-center justify-center h-full gap-4 opacity-50 select-none">
              <BookOpen className="w-14 h-14 text-slate-600" />
              <div className="text-center">
                <p className="text-slate-400 font-medium">Enter a topic above to get started</p>
                <p className="text-slate-600 text-sm mt-1">
                  Fetches recent papers from arXiv and generates a curated digest
                </p>
              </div>
            </div>
          )}

          {/* Digest result */}
          {digest && (
            <div className="max-w-3xl mx-auto">
              <article className="prose prose-invert prose-slate max-w-none
                prose-headings:font-bold
                prose-h1:text-2xl prose-h1:mb-4
                prose-h2:text-lg prose-h2:border-b prose-h2:border-slate-700 prose-h2:pb-1 prose-h2:mt-6
                prose-h3:text-base prose-h3:text-indigo-300
                prose-p:text-slate-300 prose-p:leading-relaxed
                prose-a:text-indigo-400 hover:prose-a:text-indigo-300 prose-a:no-underline hover:prose-a:underline
                prose-strong:text-slate-100
                prose-ul:text-slate-300 prose-li:marker:text-indigo-400
                prose-code:bg-slate-800 prose-code:text-indigo-300 prose-code:rounded prose-code:px-1 prose-code:text-sm
                prose-blockquote:border-indigo-500 prose-blockquote:text-slate-400">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{digest}</ReactMarkdown>
              </article>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
