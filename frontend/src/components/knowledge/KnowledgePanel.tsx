import React, { useCallback, useEffect, useState } from "react";
import type { IndexedDocument } from "../../types/knowledge";

export const KnowledgePanel: React.FC<{ projectId: string; apiBaseUrl?: string }> = ({ projectId, apiBaseUrl = "" }) => {
  const [docs, setDocs] = useState<IndexedDocument[]>([]);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fetchDocs = useCallback(async () => { try { const res = await fetch(`${apiBaseUrl}/api/projects/${projectId}/docs`); if (res.ok) setDocs((await res.json()).documents ?? []); } catch { setError("Backend offline"); } }, [apiBaseUrl, projectId]);
  useEffect(() => { void fetchDocs(); }, [fetchDocs]);
  const uploadFiles = async (files: FileList | null) => {
    if (!files?.length) return;
    setUploading(true); setError(null);
    try { for (const file of Array.from(files)) { const form = new FormData(); form.append("file", file); const res = await fetch(`${apiBaseUrl}/api/projects/${projectId}/docs/upload`, { method: "POST", body: form }); if (!res.ok) throw new Error(`Failed uploading ${file.name}`); } await fetchDocs(); }
    catch (e) { setError(e instanceof Error ? e.message : "Upload failed"); }
    finally { setUploading(false); }
  };
  return (
    <div className="flex flex-1 flex-col gap-3 overflow-hidden">
      <div className="flex items-center justify-between"><span className="text-xs font-semibold text-slate-200">Neon pgvector Docs</span><button type="button" disabled={uploading} onClick={() => void fetch(`${apiBaseUrl}/api/projects/${projectId}/docs/index-workspace`, { method: "POST" }).then(fetchDocs)} className="rounded border border-indigo-500/40 px-2 py-0.5 text-[11px] font-medium text-indigo-300">Reindex</button></div>
      <label className="flex cursor-pointer flex-col items-center rounded-xl border-2 border-dashed border-slate-700 bg-slate-900/60 p-3 text-center">
        <input type="file" multiple accept=".pdf,.docx,.xlsx,.csv,.zip,.md,.txt,.py,.ts,.tsx,.js,.json,.yaml,.sql" className="hidden" onChange={(e) => void uploadFiles(e.target.files)} />
        <span className="text-xs text-slate-200">{uploading ? "Embedding on CPU..." : "Drop PDF, DOCX, XLSX, CSV, ZIP, or code"}</span>
      </label>
      {error && <p className="text-xs text-rose-300">{error}</p>}
      <ul className="flex-1 space-y-2 overflow-y-auto">{docs.map((doc) => <li key={doc.id} className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-900/70 px-3 py-2 text-xs"><span className="truncate font-mono text-slate-100">{doc.filename} ({doc.chunk_count})</span><button type="button" onClick={() => void fetch(`${apiBaseUrl}/api/projects/${projectId}/docs/${doc.id}`, { method: "DELETE" }).then(fetchDocs)} className="text-rose-400">Delete</button></li>)}</ul>
    </div>
  );
};
