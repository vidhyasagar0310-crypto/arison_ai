import React from "react";
import type { AgentSummary } from "../../types/chat";

export const AgentSwitcher: React.FC<{ agents: AgentSummary[]; selectedSlug: string; disabled?: boolean; onChange: (slug: string) => void }> = ({ agents, selectedSlug, disabled = false, onChange }) => (
  <select
    aria-label="Select Arison agent mode"
    value={selectedSlug}
    disabled={disabled || agents.length === 0}
    onChange={(e) => onChange(e.target.value)}
    className="rounded-lg border border-slate-700/80 bg-slate-900 px-2.5 py-1 text-xs font-medium text-slate-100 focus:border-indigo-500 focus:outline-none"
  >
    {agents.map((agent) => (
      <option key={agent.slug} value={agent.slug}>{agent.name} ({agent.default_model})</option>
    ))}
  </select>
);
