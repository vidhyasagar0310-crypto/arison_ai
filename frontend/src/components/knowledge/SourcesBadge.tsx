import React, { useState } from "react";
import type { RetrievedSource } from "../../types/knowledge";

export const SourcesBadge: React.FC<{ sources: RetrievedSource[] }> = ({ sources }) => {
  const [expanded, setExpanded] = useState(false);
  if (sources.length === 0) return null;
  return (
    <div className="mt-2">
      <button type="button" onClick={() => setExpanded((p) => !p)} className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-xs font-medium text-slate-200"><span>Sources Used ({sources.length})</span><span className="text-[10px]">{expanded ? "▲" : "▼"}</span></button>
      {expanded && <ul className="mt-2 space-y-2 rounded-lg border border-slate-800 bg-slate-950/80 p-3">{sources.map((src) => <li key={`${src.document_id}-${src.chunk_index}`} className="rounded border border-slate-800 bg-slate-900/70 p-2 text-xs"><div className="flex justify-between font-mono text-[11px]"><span className="text-indigo-300">{src.filename}</span><span className="text-slate-400">{(src.score * 100).toFixed(0)}%</span></div><p className="mt-1 whitespace-pre-wrap text-slate-300">{src.content}</p></li>)}</ul>}
    </div>
  );
};
