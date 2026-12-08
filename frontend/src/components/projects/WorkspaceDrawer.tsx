import React, { useCallback, useEffect, useState } from "react";
import type { ParallelTaskItem } from "../../types/chat";
import type { WorkspaceFileEntry } from "../../types/knowledge";
import { KnowledgePanel } from "../knowledge/KnowledgePanel";

export const WorkspaceDrawer: React.FC<{ projectId: string; selectedSubAgent: ParallelTaskItem | null; apiBaseUrl?: string }> = ({ projectId, selectedSubAgent, apiBaseUrl = "" }) => {
  const [tab, setTab] = useState<"files" | "knowledge" | "subagent">("files");
  const [files, setFiles] = useState<WorkspaceFileEntry[]>([]);
  const [selectedFile, setSelectedFile] = useState<{ path: string; content: string } | null>(null);
  useEffect(() => { if (selectedSubAgent) setTab("subagent"); }, [selectedSubAgent]);
  const loadFiles = useCallback(async () => { try { const res = await fetch(`${apiBaseUrl}/api/projects/${projectId}/files`); if (res.ok) setFiles((await res.json()).files ?? []); } catch { setFiles([]); } }, [apiBaseUrl, projectId]);
  useEffect(() => { void loadFiles(); }, [loadFiles]);
  const openFile = async (path: string) => { const res = await fetch(`${apiBaseUrl}/api/projects/${projectId}/files/content?path=${encodeURIComponent(path)}`); if (res.ok) setSelectedFile(await res.json()); };

  return (
    <aside className="flex h-full flex-col border-l border-slate-800 bg-slate-950 p-3">
      <div className="mb-3 flex gap-1 rounded-lg border border-slate-800 bg-slate-900 p-0.5 text-xs">
        <button type="button" onClick={() => setTab("files")} className={`flex-1 rounded py-1 font-medium ${tab === "files" ? "bg-indigo-600 text-white" : "text-slate-400"}`}>Files</button>
        <button type="button" onClick={() => setTab("knowledge")} className={`flex-1 rounded py-1 font-medium ${tab === "knowledge" ? "bg-indigo-600 text-white" : "text-slate-400"}`}>Knowledge</button>
        {selectedSubAgent && <button type="button" onClick={() => setTab("subagent")} className={`flex-1 rounded py-1 font-medium ${tab === "subagent" ? "bg-indigo-600 text-white" : "text-slate-400"}`}>Agent</button>}
      </div>
      {tab === "files" && (
        <div className="flex flex-1 flex-col gap-3 overflow-hidden">
          <div className="flex items-center justify-between"><span className="text-[11px] font-semibold uppercase text-slate-400">./workspace/default</span><button type="button" onClick={() => void loadFiles()} className="text-[11px] text-indigo-300 hover:underline">Refresh</button></div>
          <ul className="max-h-56 space-y-1 overflow-y-auto">{files.filter((f) => !f.is_dir).map((f) => <li key={f.path}><button type="button" onClick={() => void openFile(f.path)} className="flex w-full items-center justify-between rounded px-2 py-1.5 text-left font-mono text-xs text-slate-300 hover:bg-slate-900"><span className="truncate">{f.path}</span><span className="text-[10px] text-slate-500">{f.size}B</span></button></li>)}</ul>
          {selectedFile && <div className="flex flex-1 flex-col overflow-hidden rounded-lg border border-slate-800 bg-slate-900"><div className="border-b border-slate-800 px-3 py-1.5 font-mono text-[11px] text-indigo-300">{selectedFile.path}</div><pre className="flex-1 overflow-auto p-3 font-mono text-[11px] text-slate-200">{selectedFile.content}</pre></div>}
        </div>
      )}
      {tab === "knowledge" && <KnowledgePanel projectId={projectId} apiBaseUrl={apiBaseUrl} />}
      {tab === "subagent" && selectedSubAgent && <div className="flex flex-1 flex-col overflow-hidden rounded-lg border border-slate-800 bg-slate-900 p-3"><div className="mb-2 flex items-center justify-between"><span className="text-xs font-semibold text-indigo-300">{selectedSubAgent.label}</span><span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] uppercase text-emerald-300">{selectedSubAgent.status}</span></div><pre className="flex-1 overflow-auto whitespace-pre-wrap font-mono text-xs text-slate-200">{selectedSubAgent.output || "Waiting for output..."}</pre></div>}
    </aside>
  );
};
