import React, { useState } from "react";
import type { ExecutionTrace } from "../../types/chat";

function toolOriginTag(name: string): string | null {
  if (name.startsWith("mcp__")) return "MCP";
  if (name.includes("host_") || name === "launch_app") return "HOST";
  if (name === "generate_image" || name === "generate_video") return "MEDIA";
  return null;
}

export const ExecutionTracePill: React.FC<{ trace: ExecutionTrace }> = ({ trace }) => {
  const [open, setOpen] = useState(false);
  const seconds = (trace.latency_ms / 1000).toFixed(2);
  const toolSummary = trace.tools.length > 0 ? trace.tools.map((t) => `${t.tool_name} (${t.tier})`).join(", ") : "no tools";
  const tags = Array.from(new Set(trace.tools.map((t) => toolOriginTag(t.tool_name)).filter(Boolean))) as string[];

  return (
    <div className="mb-2">
      <button type="button" onClick={() => setOpen((p) => !p)} className="inline-flex flex-wrap items-center gap-1.5 rounded-full border border-slate-700/80 bg-slate-950/80 px-2.5 py-0.5 font-mono text-[11px] text-slate-300 hover:border-indigo-500/50">
        <span className="text-indigo-300">Retrieved {trace.chunks_count} chunks</span><span>·</span>
        <span>{trace.model}</span><span>·</span>
        <span>{toolSummary}</span><span>·</span>
        <span className="text-emerald-300">{seconds}s</span>
        {tags.map((tag) => (
          <span key={tag} className="rounded bg-violet-500/20 px-1.5 py-0.5 text-[9px] font-bold text-violet-200">{tag}</span>
        ))}
        <span className="text-[10px] text-slate-500">{open ? "▲" : "▼"}</span>
      </button>
      {open && (
        <div className="mt-2 space-y-2 rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs">
          <div className="flex flex-wrap gap-3 font-mono text-[11px] text-slate-400"><span>Route: {trace.route.toUpperCase()}</span><span>Latency: {trace.latency_ms}ms</span></div>
          {trace.tools.length > 0 && (
            <ul className="space-y-1">
              {trace.tools.map((t, idx) => (
                <li key={idx} className="rounded bg-slate-900 px-2 py-1 font-mono text-[11px] text-slate-300">
                  [{t.tier}/{t.status}] {t.tool_name}({JSON.stringify(t.args)})
                </li>
              ))}
            </ul>
          )}
          {trace.sources.length > 0 && (
            <ul className="space-y-1">
              {trace.sources.map((s) => (
                <li key={`${s.document_id}-${s.chunk_index}`} className="rounded bg-slate-900 p-2 text-[11px]">
                  <div className="flex justify-between font-mono text-indigo-300"><span>{s.filename}</span><span>{(s.score * 100).toFixed(0)}%</span></div>
                  <p className="mt-1 line-clamp-2 text-slate-400">{s.content}</p>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
};
