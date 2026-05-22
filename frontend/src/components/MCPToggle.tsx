import { useEffect, useState } from "react";

type ResearchSourceMode = "arxiv" | "mcp";

type ToolsStatusResponse = {
  mcp_enabled: boolean;
  use_mcp_tools: boolean;
  available_servers: Array<{ name: string; status: string; tools: number }>;
  available_tools: string[];
};

const BASE = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000/api";

async function fetchToolsStatus(): Promise<ToolsStatusResponse | null> {
  try {
    const token = localStorage.getItem("token");
    const response = await fetch(`${BASE}/v1/tools/status`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
    });
    if (!response.ok) return null;
    return (await response.json()) as ToolsStatusResponse;
  } catch {
    return null;
  }
}

export function MCPToggle({
  useMcpTools,
  sourceMode,
  onUseMcpToolsChange,
  onSourceModeChange,
}: {
  useMcpTools: boolean;
  sourceMode: ResearchSourceMode;
  onUseMcpToolsChange: (next: boolean) => void;
  onSourceModeChange: (next: ResearchSourceMode) => void;
}) {
  const [status, setStatus] = useState<ToolsStatusResponse | null>(null);

  useEffect(() => {
    fetchToolsStatus().then((payload) => setStatus(payload));
  }, [useMcpTools]);

  const connectedServers = status?.available_servers?.filter((s) => s.status === "connected").length ?? 0;

  return (
    <div className="flex items-center gap-2">
      <button
        type="button"
        onClick={() => onUseMcpToolsChange(!useMcpTools)}
        className={`rounded-lg border px-2 py-1 text-xs transition-colors ${
          useMcpTools
            ? "border-emerald-400 bg-emerald-500/20 text-emerald-100"
            : "border-slate-600 bg-slate-900 text-slate-300 hover:bg-slate-800"
        }`}
        title="Toggle MCP tools"
      >
        MCP {useMcpTools ? "ON" : "OFF"}
      </button>

      <select
        value={sourceMode}
        onChange={(event) => onSourceModeChange(event.target.value as ResearchSourceMode)}
        className="rounded-lg border border-slate-600 bg-slate-900 px-2 py-1 text-xs text-slate-200"
        title="Research source"
      >
        <option value="arxiv">Source: arXiv</option>
        <option value="mcp">Source: MCP</option>
      </select>

      <span className="rounded-full border border-slate-700 bg-slate-900 px-2 py-1 text-[10px] uppercase tracking-wide text-slate-300">
        Servers {connectedServers}
      </span>
    </div>
  );
}
