import React, { useCallback, useEffect, useState } from "react";
import type { RoutingMode, VramStatus } from "../../types/chat";

export const ModelVramPill: React.FC<{ routingMode: RoutingMode; apiBaseUrl?: string }> = ({ routingMode, apiBaseUrl = "" }) => {
  const [status, setStatus] = useState<VramStatus>({ active_local_model: null, vram_gb: 0, status: "cold" });
  const [unloading, setUnloading] = useState(false);

  const refresh = useCallback(async () => {
    try { const res = await fetch(`${apiBaseUrl}/api/models/status`); if (res.ok) setStatus(await res.json()); }
    catch { setStatus({ active_local_model: null, vram_gb: 0, status: "offline" }); }
  }, [apiBaseUrl]);

  useEffect(() => { void refresh(); const t = window.setInterval(() => void refresh(), 12000); return () => window.clearInterval(t); }, [refresh]);

  const handleUnload = async () => { setUnloading(true); try { await fetch(`${apiBaseUrl}/api/models/unload`, { method: "POST" }); await refresh(); } finally { setUnloading(false); } };

  const label = routingMode === "cloud_parallel" ? "Cloud: Gemini Flash" : status.status === "hot" && status.active_local_model ? `Local: ${status.active_local_model} (${status.vram_gb} GB)` : status.status === "offline" ? "Ollama: Offline" : "Local: Cold (0 GB)";

  return (
    <div className="flex items-center gap-2 rounded-full border border-slate-700/80 bg-slate-900 px-2.5 py-1 text-xs">
      <span className={`h-2 w-2 rounded-full ${status.status === "hot" ? "bg-emerald-400" : status.status === "offline" ? "bg-rose-400" : "bg-slate-500"}`} />
      <span className="font-mono text-[11px] text-slate-200">{label}</span>
      {status.status === "hot" && <button type="button" disabled={unloading} onClick={() => void handleUnload()} className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-rose-300 hover:bg-rose-500/30">{unloading ? "..." : "Unload"}</button>}
    </div>
  );
};
