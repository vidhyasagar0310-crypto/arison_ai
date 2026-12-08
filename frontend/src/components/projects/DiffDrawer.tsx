import React from "react";
import type { ToolApprovalPayload } from "../../types/chat";

function parseSideBySide(unified: string): { left: string[]; right: string[] } {
  const left: string[] = [];
  const right: string[] = [];
  for (const line of unified.split("\n")) {
    if (line.startsWith("---") || line.startsWith("+++") || line.startsWith("@@")) continue;
    if (line.startsWith("-")) { left.push(line.slice(1)); right.push(""); }
    else if (line.startsWith("+")) { left.push(""); right.push(line.slice(1)); }
    else { const clean = line.startsWith(" ") ? line.slice(1) : line; left.push(clean); right.push(clean); }
  }
  return { left, right };
}

export const DiffDrawer: React.FC<{ approval: ToolApprovalPayload | null; onClose: () => void; onDecision: (req: ToolApprovalPayload, approved: boolean) => void }> = ({ approval, onClose, onDecision }) => {
  if (!approval) return null;
  const { left, right } = parseSideBySide(approval.preview);
  const isUpgrade = approval.tool_name === "update_agent_config";
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-950/70 backdrop-blur-sm" onClick={onClose}>
      <div className="flex h-full w-full max-w-4xl flex-col border-l border-slate-700 bg-slate-900 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <header className="flex items-center justify-between border-b border-slate-800 px-5 py-3">
          <div>
            <span className={`rounded px-2 py-0.5 font-mono text-xs font-semibold ${isUpgrade ? "bg-violet-500/25 text-violet-200" : "bg-amber-500/20 text-amber-300"}`}>
              {isUpgrade ? "Agent Upgrade Proposal" : approval.tool_name}
            </span>
            <span className="ml-2 font-mono text-sm text-slate-100">{approval.target}</span>
          </div>
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => { onDecision(approval, false); onClose(); }} className="rounded-lg border border-rose-500/40 px-3 py-1.5 text-xs font-semibold text-rose-300">Reject</button>
            <button type="button" onClick={() => { onDecision(approval, true); onClose(); }} className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white">{isUpgrade ? "Approve & Reload" : "Approve & Apply"}</button>
            <button type="button" onClick={onClose} className="rounded px-2 py-1 text-slate-400 hover:bg-slate-800">×</button>
          </div>
        </header>
        <div className="grid flex-1 grid-cols-2 divide-x divide-slate-800 overflow-auto bg-slate-950 font-mono text-xs">
          <div><div className="border-b border-slate-800 bg-rose-950/30 px-3 py-1.5 text-[11px] font-semibold text-rose-300">Before</div>{left.map((line, i) => <div key={i} className={`flex px-2 leading-5 ${line && !right[i] ? "bg-rose-950/50 text-rose-200" : "text-slate-300"}`}><span className="w-8 select-none text-slate-600">{i + 1}</span><span className="whitespace-pre">{line || " "}</span></div>)}</div>
          <div><div className="border-b border-slate-800 bg-emerald-950/30 px-3 py-1.5 text-[11px] font-semibold text-emerald-300">After</div>{right.map((line, i) => <div key={i} className={`flex px-2 leading-5 ${line && !left[i] ? "bg-emerald-950/50 text-emerald-200" : "text-slate-300"}`}><span className="w-8 select-none text-slate-600">{i + 1}</span><span className="whitespace-pre">{line || " "}</span></div>)}</div>
        </div>
      </div>
    </div>
  );
};
