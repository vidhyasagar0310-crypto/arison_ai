import React, { useState } from "react";
import type { ApprovalStatus, ToolApprovalPayload } from "../../types/chat";

export const ToolApprovalCard: React.FC<{
  request: ToolApprovalPayload;
  status: ApprovalStatus;
  onDecision: (request: ToolApprovalPayload, approved: boolean, reason?: string) => void;
  onInspectDiff?: (request: ToolApprovalPayload) => void;
}> = ({ request, status, onDecision, onInspectDiff }) => {
  const [submitting, setSubmitting] = useState(false);
  const isYamlUpgrade = request.tool_name === "update_agent_config";
  const isCodeUpgrade = request.tool_name === "self_upgrade_code";

  const handleAction = (approved: boolean) => {
    if (status !== "pending" || submitting) return;
    setSubmitting(true);
    onDecision(request, approved, approved ? undefined : "Rejected in UI");
  };

  const borderCls = isCodeUpgrade
    ? "border-emerald-500/50"
    : isYamlUpgrade
      ? "border-violet-500/50"
      : "border-amber-500/40";

  const headerCls = isCodeUpgrade
    ? "bg-emerald-500/15"
    : isYamlUpgrade
      ? "bg-violet-500/15"
      : "bg-amber-500/10";

  const badgeCls = isCodeUpgrade
    ? "bg-emerald-500/25 text-emerald-200"
    : isYamlUpgrade
      ? "bg-violet-500/25 text-violet-200"
      : "bg-amber-500/20 text-amber-300";

  const badgeLabel = isCodeUpgrade
    ? "Verified Code Upgrade"
    : isYamlUpgrade
      ? "Agent Upgrade Proposal"
      : request.tool_name;

  const approveLabel = isCodeUpgrade
    ? "Approve & Merge"
    : isYamlUpgrade
      ? "Approve & Reload"
      : "Approve & Run";

  return (
    <section className={`my-3 overflow-hidden rounded-xl border bg-slate-900/95 shadow-sm ${borderCls}`}>
      <header className={`flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-2.5 ${headerCls}`}>
        <div className="flex items-center gap-2">
          <span className={`rounded px-2 py-0.5 font-mono text-xs font-semibold ${badgeCls}`}>{badgeLabel}</span>
          <span className="truncate font-mono text-xs text-slate-200">{request.target}</span>
        </div>
        <div className="flex items-center gap-2">
          {onInspectDiff && (isCodeUpgrade || isYamlUpgrade || request.tool_name === "write_file" || request.tool_name === "edit_file") && (
            <button type="button" onClick={() => onInspectDiff(request)} className="rounded border border-indigo-500/40 px-2 py-0.5 text-[11px] font-medium text-indigo-300 hover:bg-indigo-500/15">
              Side-by-Side Diff
            </button>
          )}
          {status !== "pending" && (
            <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${status === "approved" ? "bg-emerald-500/20 text-emerald-300" : "bg-rose-500/20 text-rose-300"}`}>
              {status === "approved" ? "Approved" : "Rejected"}
            </span>
          )}
        </div>
      </header>

      {request.verification_summary && (
        <div className="border-b border-slate-800 bg-emerald-950/30 px-4 py-1.5 font-mono text-[11px] text-emerald-300">
          Verified: {request.verification_summary}
        </div>
      )}

      {request.rationale && (
        <div className="border-b border-slate-800 bg-slate-900 px-4 py-2 text-xs text-slate-300">{request.rationale}</div>
      )}

      <pre className="max-h-56 overflow-auto bg-slate-950 py-2">
        {request.preview.split("\n").map((line, idx) => {
          const color = line.startsWith("+") && !line.startsWith("+++")
            ? "bg-emerald-950/60 text-emerald-300"
            : line.startsWith("-") && !line.startsWith("---")
              ? "bg-rose-950/60 text-rose-300"
              : line.startsWith("@@")
                ? "text-sky-400"
                : "text-slate-200";
          return <div key={idx} className={`px-2 font-mono text-xs leading-5 ${color}`}>{line || " "}</div>;
        })}
      </pre>

      {status === "pending" && (
        <footer className="flex items-center justify-end gap-2 border-t border-slate-800 px-4 py-2.5">
          <button type="button" disabled={submitting} onClick={() => handleAction(false)} className="rounded-lg border border-rose-500/40 px-3.5 py-1.5 text-xs font-semibold text-rose-300 hover:bg-rose-500/15 disabled:opacity-50">
            Reject
          </button>
          <button type="button" disabled={submitting} onClick={() => handleAction(true)} className="rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50">
            {approveLabel}
          </button>
        </footer>
      )}
    </section>
  );
};
