import React, { useState } from "react";
import type { GoalItem } from "../../types/chat";

export const GoalQueueStrip: React.FC<{ goal: GoalItem | null; onPause: (id: string) => void; onCancel: (id: string) => void }> = ({ goal, onPause, onCancel }) => {
  const [collapsed, setCollapsed] = useState(false);
  if (!goal) return null;

  const doneCount = goal.steps.filter((s) => s.status === "done").length;
  const activeStep = Math.min(doneCount + 1, Math.max(goal.steps.length, 1));

  const statusMeta: Record<GoalItem["status"], { label: string; cls: string }> = {
    running: { label: "Running", cls: "border-indigo-500/40 bg-indigo-500/15 text-indigo-200" },
    yielded: { label: "Yielded to User", cls: "border-amber-500/50 bg-amber-500/15 text-amber-200" },
    paused: { label: "Paused on Approval", cls: "border-amber-500/50 bg-amber-500/15 text-amber-200" },
    completed: { label: "Completed", cls: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300" },
    stopped: { label: "Stopped", cls: "border-rose-500/40 bg-rose-500/15 text-rose-300" },
    failed: { label: "Failed", cls: "border-rose-500/40 bg-rose-500/15 text-rose-300" },
  };
  const badge = statusMeta[goal.status];

  return (
    <div aria-live="polite" className="mb-2 rounded-xl border border-slate-800 bg-slate-900/95 px-3 py-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button type="button" onClick={() => setCollapsed((p) => !p)} className="flex min-w-0 items-center gap-2 text-left text-xs">
          <span className="font-mono text-[10px] text-slate-400">{collapsed ? "▸" : "▾"}</span>
          <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${badge.cls}`}>{badge.label}</span>
          <span className="font-mono text-[11px] text-indigo-300">Step {activeStep}/{goal.steps.length}</span>
          <span className="max-w-md truncate font-medium text-slate-100">{goal.goal}</span>
        </button>

        {(goal.status === "running" || goal.status === "paused" || goal.status === "yielded") && (
          <div className="flex items-center gap-1.5">
            {goal.status === "running" && (
              <button type="button" onClick={() => onPause(goal.id)} className="rounded border border-amber-500/40 px-2 py-0.5 text-[11px] text-amber-300 hover:bg-amber-500/15">
                Pause
              </button>
            )}
            <button type="button" onClick={() => onCancel(goal.id)} className="rounded border border-rose-500/40 px-2 py-0.5 text-[11px] text-rose-300 hover:bg-rose-500/15">
              Cancel
            </button>
          </div>
        )}
      </div>

      {goal.status === "yielded" && (
        <div className="mt-1.5 rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-[11px] text-amber-200">
          {goal.status_note || "Paused — prioritizing your direct command"}
        </div>
      )}

      {!collapsed && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {goal.steps.map((s) => (
            <span key={s.index} className={`rounded-full border px-2.5 py-0.5 text-[11px] ${s.status === "done" ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300" : s.status === "running" ? "border-indigo-500/50 bg-indigo-500/15 text-indigo-200 animate-pulse" : s.status === "paused" ? "border-amber-500/50 bg-amber-500/10 text-amber-200" : "border-slate-800 bg-slate-950 text-slate-400"}`}>
              {s.index}. {s.title.slice(0, 44)}
            </span>
          ))}
        </div>
      )}
    </div>
  );
};
