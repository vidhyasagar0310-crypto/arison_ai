import React, { useCallback, useEffect, useState } from "react";
import type { RestrictLevel } from "../../types/chat";

interface McpServerItem {
  name: string;
  transport: string;
  enabled: boolean;
}

interface McpToolItem {
  qualified_name: string;
  server_name: string;
  tool_name: string;
  description: string;
}

interface ConnectorsResponse {
  mcp_servers: McpServerItem[];
  discovered_tools: McpToolItem[];
  host_access: {
    enabled: boolean;
    allowed_directories: string[];
    allowed_apps: string[];
    blocked_directories: string[];
  };
  restrict_index: RestrictLevel;
}

interface ConnectorsDrawerProps {
  open: boolean;
  restrictIndex: RestrictLevel;
  apiBaseUrl?: string;
  onClose: () => void;
  onReloaded?: () => void;
}

export const ConnectorsDrawer: React.FC<ConnectorsDrawerProps> = ({
  open,
  restrictIndex,
  apiBaseUrl = "",
  onClose,
  onReloaded,
}) => {
  const [tab, setTab] = useState<"mcp" | "host">("mcp");
  const [data, setData] = useState<ConnectorsResponse | null>(null);
  const [reloading, setReloading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetchConnectors = useCallback(async () => {
    setError(null);
    try {
      const res = await fetch(`${apiBaseUrl}/api/system/connectors`);
      if (!res.ok) throw new Error(`Failed to load connectors (${res.status})`);
      setData(await res.json());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backend offline");
    }
  }, [apiBaseUrl]);

  useEffect(() => {
    if (open) void fetchConnectors();
  }, [open, restrictIndex, fetchConnectors]);

  const handleReloadConfigs = async () => {
    setReloading(true);
    setError(null);
    try {
      const res = await fetch(`${apiBaseUrl}/api/configs/reload`, { method: "POST" });
      if (!res.ok) throw new Error("Config reload failed");
      await fetchConnectors();
      onReloaded?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reload failed");
    } finally {
      setReloading(false);
    }
  };

  if (!open) return null;

  const isLocked = restrictIndex === 0;

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-950/70 backdrop-blur-sm" onClick={onClose}>
      <aside
        role="dialog"
        aria-label="Connectors and Host Access"
        className="flex h-full w-full max-w-xl flex-col border-l border-slate-700 bg-slate-900 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-center justify-between border-b border-slate-800 px-5 py-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">Connectors &amp; Laptop Access</h2>
            <p className="text-[11px] text-slate-400">Dynamic MCP plugins &amp; allowlisted Host Bridge</p>
          </div>
          <button type="button" onClick={onClose} className="rounded px-2 py-1 text-slate-400 hover:bg-slate-800 hover:text-white">
            ×
          </button>
        </header>

        <div className="border-b border-slate-800 px-5 py-2.5">
          <div className="inline-flex w-full rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setTab("mcp")}
              className={`flex-1 rounded-md py-1.5 font-medium transition ${tab === "mcp" ? "bg-indigo-600 text-white" : "text-slate-400 hover:text-slate-200"}`}
            >
              MCP &amp; Agents
            </button>
            <button
              type="button"
              onClick={() => setTab("host")}
              className={`flex-1 rounded-md py-1.5 font-medium transition ${tab === "host" ? "bg-indigo-600 text-white" : "text-slate-400 hover:text-slate-200"}`}
            >
              Laptop Access (Host Bridge)
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
          {error && (
            <div role="alert" className="rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-rose-200">
              {error}
            </div>
          )}

          {tab === "mcp" && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <span className="font-semibold uppercase tracking-wide text-slate-400">Configured MCP Servers</span>
                <button
                  type="button"
                  disabled={reloading}
                  onClick={() => void handleReloadConfigs()}
                  className="rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1 font-semibold text-indigo-200 hover:bg-indigo-500/25 disabled:opacity-50"
                >
                  {reloading ? "Reloading..." : "Reload Configs"}
                </button>
              </div>

              <ul className="space-y-2">
                {(data?.mcp_servers ?? []).map((srv) => (
                  <li key={srv.name} className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/80 px-3 py-2.5">
                    <div>
                      <span className="font-mono font-semibold text-slate-100">{srv.name}</span>
                      <span className="ml-2 rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">{srv.transport}</span>
                    </div>
                    <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${srv.enabled ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-800 text-slate-400"}`}>
                      {srv.enabled ? "Enabled" : "Disabled"}
                    </span>
                  </li>
                ))}
                {data && data.mcp_servers.length === 0 && (
                  <li className="rounded-lg border border-slate-800 bg-slate-950/50 p-3 text-slate-500">No MCP servers configured in configs/mcp_servers.yaml.</li>
                )}
              </ul>

              <div>
                <h3 className="mb-2 font-semibold uppercase tracking-wide text-slate-400">
                  Discovered MCP Tools ({data?.discovered_tools.length ?? 0})
                </h3>
                <ul className="space-y-2">
                  {(data?.discovered_tools ?? []).map((tool) => (
                    <li key={tool.qualified_name} className="rounded-lg border border-slate-800 bg-slate-950/80 p-3">
                      <div className="flex items-center justify-between">
                        <span className="font-mono font-semibold text-indigo-300">{tool.qualified_name}</span>
                        <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">Tier 2 Approve</span>
                      </div>
                      <p className="mt-1 text-slate-400">{tool.description}</p>
                    </li>
                  ))}
                  {data && data.discovered_tools.length === 0 && (
                    <li className="rounded-lg border border-slate-800 bg-slate-950/50 p-3 text-slate-500">
                      Enable a server in <span className="font-mono">configs/mcp_servers.yaml</span> and click Reload Configs to discover tools.
                    </li>
                  )}
                </ul>
              </div>
            </div>
          )}

          {tab === "host" && (
            <div className="space-y-4">
              {isLocked && (
                <div role="alert" className="rounded-xl border border-rose-500/50 bg-rose-500/15 px-4 py-3 text-rose-200">
                  <div className="font-semibold">Host Bridge Locked</div>
                  <p className="mt-0.5 text-[11px] text-rose-300">
                    Restrict Index is 0 (Locked). All laptop folder access and app launches are disabled until you switch to Supervised (1) or Auto (2).
                  </p>
                </div>
              )}

              <div>
                <h3 className="mb-2 font-semibold uppercase tracking-wide text-slate-400">Allowlisted Folders</h3>
                <ul className="space-y-1.5">
                  {(data?.host_access.allowed_directories ?? []).map((dir) => (
                    <li key={dir} className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/80 px-3 py-2 font-mono text-slate-200">
                      <span>{dir}</span>
                      <span className={`text-[10px] font-semibold ${isLocked ? "text-rose-400" : "text-emerald-300"}`}>
                        {isLocked ? "LOCKED" : "ALLOWLISTED"}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>

              <div>
                <h3 className="mb-2 font-semibold uppercase tracking-wide text-slate-400">Allowlisted Apps (Tier 2 Approval)</h3>
                <div className="flex flex-wrap gap-2">
                  {(data?.host_access.allowed_apps ?? []).map((app) => (
                    <span key={app} className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1 font-mono text-slate-200">
                      {app}
                    </span>
                  ))}
                </div>
              </div>

              <div>
                <h3 className="mb-2 font-semibold uppercase tracking-wide text-slate-400">Permanently Blocked OS Paths</h3>
                <div className="flex flex-wrap gap-1.5">
                  {(data?.host_access.blocked_directories ?? []).map((dir) => (
                    <span key={dir} className="rounded border border-rose-500/30 bg-rose-950/30 px-2 py-0.5 font-mono text-[11px] text-rose-300">
                      {dir}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      </aside>
    </div>
  );
};
