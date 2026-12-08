import React from "react";
import type { ParallelTaskItem } from "../../types/chat";

export const ParallelTasksStrip: React.FC<{ tasks: ParallelTaskItem[]; selectedTaskId: string | null; onSelectTask: (task: ParallelTaskItem) => void }> = ({ tasks, selectedTaskId, onSelectTask }) => {
  if (tasks.length === 0) return null;
  const styles: Record<ParallelTaskItem["status"], string> = { queued: "border-slate-700 bg-slate-900 text-slate-400", running: "border-indigo-500/50 bg-indigo-500/15 text-indigo-200 animate-pulse", done: "border-emerald-500/40 bg-emerald-500/10 text-emerald-200", failed: "border-rose-500/40 bg-rose-500/15 text-rose-300" };
  return (
    <div aria-live="polite" className="mb-2 grid grid-cols-1 gap-2 sm:grid-cols-3">
      {tasks.map((task) => (
        <button key={task.id} type="button" onClick={() => onSelectTask(task)} className={`flex flex-col rounded-lg border p-2 text-left transition hover:border-indigo-400 ${styles[task.status]} ${task.id === selectedTaskId ? "ring-2 ring-indigo-500" : ""}`}>
          <div className="flex items-center justify-between gap-2"><span className="truncate text-xs font-semibold">{task.label}</span><span className="rounded bg-slate-950/60 px-1.5 py-0.5 text-[10px] uppercase">{task.status}</span></div>
          <span className="mt-0.5 text-[11px] opacity-75">{task.role || "Cloud Sub-Agent"} · Inspect</span>
        </button>
      ))}
    </div>
  );
};
