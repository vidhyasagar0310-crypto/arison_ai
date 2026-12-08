import React from "react";
import type { RoutingMode } from "../../types/chat";

const OPTIONS: { value: RoutingMode; label: string; hint: string }[] = [
  { value: "local_only", label: "Local", hint: "Ollama 4GB VRAM (private)" },
  { value: "hybrid_auto", label: "Hybrid", hint: "Local chat + Cloud escalation" },
  { value: "cloud_parallel", label: "Cloud", hint: "Gemini / DeepSeek fan-out" },
];

export const RoutingModeToggle: React.FC<{ mode: RoutingMode; onChange: (mode: RoutingMode) => void }> = ({ mode, onChange }) => (
  <div role="radiogroup" aria-label="Model routing mode" className="inline-flex rounded-lg border border-slate-700/80 bg-slate-900 p-0.5">
    {OPTIONS.map((opt) => <button key={opt.value} type="button" role="radio" aria-checked={mode === opt.value} title={opt.hint} onClick={() => onChange(opt.value)} className={`rounded-md px-2 py-1 text-[11px] font-medium transition ${mode === opt.value ? "bg-indigo-600 text-white" : "text-slate-300 hover:text-white"}`}>{opt.label}</button>)}
  </div>
);
