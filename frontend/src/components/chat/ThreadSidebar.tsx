import React from "react";
import type { ThreadSummary } from "../../types/chat";

export const ThreadSidebar: React.FC<{ threads: ThreadSummary[]; activeThreadId: string; collapsed: boolean; onToggleCollapse: () => void; onSelectThread: (id: string) => void; onNewThread: () => void; onDeleteThread: (id: string) => void }> = ({ threads, activeThreadId, collapsed, onToggleCollapse, onSelectThread, onNewThread, onDeleteThread }) => {
  if (collapsed) {
    return (
      <aside className="flex h-full flex-col items-center gap-3 border-r border-slate-800 bg-slate-950 py-3">
        <button type="button" onClick={onToggleCollapse} className="rounded p-1.5 text-xs text-slate-400 hover:bg-slate-800 hover:text-white">»</button>
        <button type="button" onClick={onNewThread} className="rounded-lg bg-indigo-600 px-2 py-1 text-xs font-bold text-white">+</button>
      </aside>
    );
  }
  return (
    <aside className="flex h-full w-56 flex-col border-r border-slate-800 bg-slate-950 p-3">
      <div className="mb-3 flex items-center justify-between"><span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">Sessions</span><button type="button" onClick={onToggleCollapse} className="rounded px-1.5 py-0.5 text-xs text-slate-400 hover:bg-slate-800">«</button></div>
      <button type="button" onClick={onNewThread} className="mb-3 w-full rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500">+ New Thread</button>
      <ul className="flex-1 space-y-1 overflow-y-auto">
        {threads.map((t) => (
          <li key={t.id} className={`group flex items-center justify-between rounded-lg px-2.5 py-2 text-xs ${t.id === activeThreadId ? "bg-slate-800 text-white" : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"}`}>
            <button type="button" onClick={() => onSelectThread(t.id)} className="min-w-0 flex-1 truncate text-left">{t.title}</button>
            <button type="button" onClick={() => onDeleteThread(t.id)} className="ml-1 hidden text-[11px] text-rose-400 group-hover:inline">×</button>
          </li>
        ))}
      </ul>
    </aside>
  );
};
