import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AgentSwitcher } from "../components/chat/AgentSwitcher";
import { CommandPalette, type PaletteCommand } from "../components/chat/CommandPalette";
import { ExecutionTracePill } from "../components/chat/ExecutionTracePill";
import { GoalQueueStrip } from "../components/chat/GoalQueueStrip";
import { ModelVramPill } from "../components/chat/ModelVramPill";
import { ParallelTasksStrip } from "../components/chat/ParallelTasksStrip";
import { RoutingModeToggle } from "../components/chat/RoutingModeToggle";
import { ThreadSidebar } from "../components/chat/ThreadSidebar";
import { ToolApprovalCard } from "../components/chat/ToolApprovalCard";
import { VoiceControls } from "../components/chat/VoiceControls";
import { SourcesBadge } from "../components/knowledge/SourcesBadge";
import { DiffDrawer } from "../components/projects/DiffDrawer";
import { WorkspaceDrawer } from "../components/projects/WorkspaceDrawer";
import { ConnectorsDrawer } from "../components/system/ConnectorsDrawer";
import type { AgentSummary, ApprovalStatus, ExecutionTrace, GoalItem, ParallelTaskItem, RestrictLevel, RoutingMode, ThreadSummary, ToolApprovalPayload, VoiceState } from "../types/chat";
import type { RetrievedSource } from "../types/knowledge";

interface ChatMessage { id: string; role: "user" | "assistant"; content: string; sources?: RetrievedSource[]; trace?: ExecutionTrace; }
interface DefaultProjectResponse { id: string; name: string; workspace_slug: string; workspace_path: string; }

const API = "";


function extractMediaAssets(text: string): { kind: "image" | "video"; url: string }[] {
  const matches: { kind: "image" | "video"; url: string }[] = [];
  const re = /\[MEDIA_ASSET:(image|video):([^\]]+)\]/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    matches.push({ kind: m[1] as "image" | "video", url: m[2] });
  }
  return matches;
}

function stripMarkdown(text: string): string {
  return text.replace(/```[\s\S]*?```/g, "code block").replace(/[`*_#>]/g, "").replace(/\s+/g, " ").trim().slice(0, 1200);
}

export const WorkspacePage: React.FC = () => {
  const [agents, setAgents] = useState<AgentSummary[]>([]);
  const [selectedAgent, setSelectedAgent] = useState("assistant");
  const [routingMode, setRoutingMode] = useState<RoutingMode>("hybrid_auto");
  const [restrictIndex, setRestrictIndex] = useState<RestrictLevel>(1);
  const [project, setProject] = useState<DefaultProjectResponse | null>(null);
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [activeThreadId, setActiveThreadId] = useState<string>("");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(true);

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [connectorsOpen, setConnectorsOpen] = useState(false);
  const [reflecting, setReflecting] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [healthBanner, setHealthBanner] = useState<{ level: "rose" | "amber"; text: string } | null>(null);
  const [wsStatus, setWsStatus] = useState<"connected" | "reconnecting" | "disconnected">("connected");
  const [wsEpoch, setWsEpoch] = useState(0);

  const [voiceState, setVoiceState] = useState<VoiceState>("idle");
  const [autoSpeak, setAutoSpeak] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const [activeGoal, setActiveGoal] = useState<GoalItem | null>(null);
  const [parallelTasks, setParallelTasks] = useState<ParallelTaskItem[]>([]);
  const [selectedSubAgent, setSelectedSubAgent] = useState<ParallelTaskItem | null>(null);
  const [approvals, setApprovals] = useState<{ payload: ToolApprovalPayload; status: ApprovalStatus }[]>([]);
  const [activeDiff, setActiveDiff] = useState<ToolApprovalPayload | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const autoSpeakRef = useRef(autoSpeak);
  autoSpeakRef.current = autoSpeak;

  const stopAudio = useCallback(() => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
    setVoiceState("idle");
  }, []);

  const speakReply = useCallback(async (rawText: string) => {
    const clean = stripMarkdown(rawText);
    if (!clean) return;
    stopAudio();
    setVoiceState("speaking");
    try {
      const res = await fetch(`${API}/api/voice/tts`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: clean }),
      });
      if (!res.ok) { setVoiceState("idle"); return; }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audioRef.current = audio;
      audio.onended = () => { URL.revokeObjectURL(url); setVoiceState("idle"); };
      audio.onerror = () => { URL.revokeObjectURL(url); setVoiceState("idle"); };
      await audio.play();
    } catch {
      setVoiceState("idle");
    }
  }, [stopAudio]);

  const refreshAgents = useCallback(async () => {
    const res = await fetch(`${API}/api/agents`).catch(() => null);
    if (res?.ok) setAgents((await res.json()).agents ?? []);
  }, []);

  const updateRestrict = useCallback(async (level: RestrictLevel) => {
    const res = await fetch(`${API}/api/system/restrict`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ restrict_index: level }),
    }).catch(() => null);
    if (res?.ok) setRestrictIndex(level);
  }, []);

  const triggerEmergencyStop = useCallback(async () => {
    stopAudio();
    const res = await fetch(`${API}/api/system/emergency-stop`, { method: "POST" }).catch(() => null);
    if (res?.ok) {
      setRestrictIndex(0);
      setBanner("Emergency Stop activated — all background goals cancelled and Restrict Index locked to 0.");
    }
  }, [stopAudio]);

  const refreshThreads = useCallback(async () => {
    const res = await fetch(`${API}/api/threads`).catch(() => null);
    if (!res?.ok) return;
    const list: ThreadSummary[] = (await res.json()).threads ?? [];
    setThreads(list);
    if (list.length > 0 && !activeThreadId) setActiveThreadId(list[0].id);
    else if (list.length === 0) {
      const created = await fetch(`${API}/api/threads`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: "New Chat", agent_slug: "assistant", model_slug: "qwen3-4b" }) }).then((r) => r.json());
      setThreads([created]);
      setActiveThreadId(created.id);
    }
  }, [activeThreadId]);

  useEffect(() => {
    void refreshAgents();
    void fetch(`${API}/api/system/restrict`).then((r) => (r.ok ? r.json() : null)).then((d) => d && setRestrictIndex(d.restrict_index)).catch(() => {});
    void fetch(`${API}/api/projects/default`).then((r) => (r.ok ? r.json() : null)).then((d) => d?.id && setProject(d)).catch(() => {});
    void refreshThreads();
  }, [refreshAgents, refreshThreads]);

  // Global shortcuts: Ctrl+K (Palette) & Ctrl+Shift+X (Emergency Stop)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "x") {
        e.preventDefault();
        void triggerEmergencyStop();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((p) => !p);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [triggerEmergencyStop]);

  // Periodic backend & Ollama health monitor
  useEffect(() => {
    let active = true;
    const checkHealth = async () => {
      try {
        const hRes = await fetch(`${API}/health`);
        if (!hRes.ok) throw new Error("Backend unhealthy");
        const mRes = await fetch(`${API}/api/models/status`);
        if (mRes.ok) {
          const mData = await mRes.json();
          if (active && mData.status === "offline") {
            setHealthBanner({ level: "amber", text: "Ollama is offline — local models unavailable (Cloud mode still works)." });
            return;
          }
        }
        if (active) setHealthBanner(null);
      } catch {
        if (active) setHealthBanner({ level: "rose", text: "Arison backend unreachable — check if Arison OS is running." });
      }
    };
    void checkHealth();
    const timer = window.setInterval(() => void checkHealth(), 15000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);

  // Load messages + resilient WebSocket with exponential backoff reconnect
  useEffect(() => {
    if (!activeThreadId) return;
    setApprovals([]); setParallelTasks([]);
    void fetch(`${API}/api/threads/${activeThreadId}/messages`)
      .then((r) => (r.ok ? r.json() : { messages: [] }))
      .then((d) => setMessages(d.messages ?? []))
      .catch(() => setMessages([]));

    let closedByCleanup = false;
    let attempt = 0;
    let retryTimer: number | undefined;
    const wsProto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${wsProto}//${window.location.host}/ws/chat/${activeThreadId}`;

    const connect = () => {
      const ws = new WebSocket(wsUrl);
      ws.onopen = () => {
        attempt = 0;
        setWsStatus("connected");
      };
      ws.onmessage = (event) => {
        const data = JSON.parse(event.data);
        if (data.type === "token") {
          setMessages((prev) => { const last = prev[prev.length - 1]; return last?.role === "assistant" ? [...prev.slice(0, -1), { ...last, content: last.content + data.content }] : [...prev, { id: crypto.randomUUID(), role: "assistant", content: data.content }]; });
        } else if (data.type === "sources") {
          setMessages((prev) => [...prev, { id: crypto.randomUUID(), role: "assistant", content: "", sources: data.sources }]);
        } else if (data.type === "trace") {
          setMessages((prev) => { const last = prev[prev.length - 1]; return last?.role === "assistant" ? [...prev.slice(0, -1), { ...last, trace: data }] : prev; });
        } else if (data.type === "parallel_status") setParallelTasks(data.tasks ?? []);
        else if (data.type === "goal_status") setActiveGoal(data.goal ?? null);
        else if (data.type === "restrict_updated") setRestrictIndex(data.restrict_index);
        else if (data.type === "emergency_stopped") { setRestrictIndex(0); setBanner("Emergency Stop activated — Restrict Index locked to 0."); }
        else if (data.type === "approval_required") setApprovals((prev) => [...prev, { payload: data, status: "pending" }]);
        else if (data.type === "done") {
          setVoiceState("idle");
          void refreshThreads();
          if (autoSpeakRef.current && data.reply) void speakReply(String(data.reply));
        }
      };
      ws.onerror = () => {
        setWsStatus("reconnecting");
      };
      ws.onclose = () => {
        if (closedByCleanup) return;
        setWsStatus("reconnecting");
        const delayMs = Math.min(1000 * 2 ** attempt, 15000);
        attempt += 1;
        retryTimer = window.setTimeout(connect, delayMs);
      };
      wsRef.current = ws;
    };

    connect();
    return () => {
      closedByCleanup = true;
      if (retryTimer !== undefined) window.clearTimeout(retryTimer);
      wsRef.current?.close();
    };
  }, [activeThreadId, wsEpoch, refreshThreads, speakReply]);

  const handleNewThread = useCallback(async () => {
    const res = await fetch(`${API}/api/threads`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: "New Chat", agent_slug: selectedAgent, model_slug: "qwen3-4b" }) });
    if (res.ok) { const created: ThreadSummary = await res.json(); setThreads((prev) => [created, ...prev]); setActiveThreadId(created.id); }
  }, [selectedAgent]);

  const handleDeleteThread = async (id: string) => {
    await fetch(`${API}/api/threads/${id}`, { method: "DELETE" });
    setThreads((prev) => prev.filter((t) => t.id !== id));
    if (id === activeThreadId) setActiveThreadId("");
  };

  const handleReflect = useCallback(async () => {
    setReflecting(true);
    try {
      const res = await fetch(`${API}/api/agents/${selectedAgent}/reflect`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ routing_mode: routingMode }) });
      if (res.ok) { const proposal: ToolApprovalPayload = await res.json(); setApprovals((prev) => [...prev, { payload: proposal, status: "pending" }]); }
    } finally { setReflecting(false); }
  }, [routingMode, selectedAgent]);

  const handleStartBackgroundGoal = async (goalText: string) => {
    if (!project || !activeThreadId || !goalText.trim()) return;
    setBanner(null);
    const res = await fetch(`${API}/api/projects/${project.id}/goals`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ goal: goalText, thread_id: activeThreadId, agent_slug: selectedAgent, routing_mode: routingMode }) });
    if (res.ok) setActiveGoal((await res.json()).goal ?? null);
    else { const err = await res.json().catch(() => ({})); setBanner(err.detail || "Could not start goal"); }
  };

  const commands = useMemo<PaletteCommand[]>(() => [
    { id: "goal", slash: "/goal", label: "Run Background Goal", hint: "Prefill /goal <task>", run: () => setInput("/goal ") },
    { id: "reflect", slash: "/reflect", label: "Reflect & Propose Upgrade", hint: "YAML diff proposal", run: () => { void handleReflect(); } },
    { id: "self_upgrade", slash: "/self-upgrade", label: "Self-Upgrade Arison Code", hint: "Isolated git worktree + tests", run: () => setInput("/self-upgrade ") },
    { id: "stop", slash: "/stop", label: "Emergency Stop (Ctrl+Shift+X)", hint: "Cancel goals & lock", run: () => { void triggerEmergencyStop(); } },
    { id: "r0", slash: "/restrict 0", label: "Restrict: Locked (0)", hint: "Read-only mode", run: () => { void updateRestrict(0); } },
    { id: "r1", slash: "/restrict 1", label: "Restrict: Supervised (1)", hint: "Approve writes/shell", run: () => { void updateRestrict(1); } },
    { id: "r2", slash: "/restrict 2", label: "Restrict: Auto-Workspace (2)", hint: "Auto file edits", run: () => { void updateRestrict(2); } },
    { id: "coder", slash: "/coder", label: "Switch to Senior Coder", hint: "qwen2.5-coder:7b", run: () => setSelectedAgent("coder") },
    { id: "architect", slash: "/architect", label: "Switch to Systems Architect", hint: "qwen3:4b", run: () => setSelectedAgent("architect") },
    { id: "assistant", slash: "/assistant", label: "Switch to Arison", hint: "qwen3:4b", run: () => setSelectedAgent("assistant") },
    { id: "index", slash: "/index", label: "Index Workspace Files", hint: "CPU -> Neon pgvector", run: () => { if (project) void fetch(`${API}/api/projects/${project.id}/docs/index-workspace`, { method: "POST" }); } },
    { id: "connectors", slash: "/connectors", label: "Open Connectors & Host Access", hint: "MCP servers & laptop bridge", run: () => setConnectorsOpen(true) },
    { id: "unload", slash: "/unload", label: "Unload Ollama VRAM", hint: "keep_alive: 0", run: () => { void fetch(`${API}/api/models/unload`, { method: "POST" }); } },
  ], [handleReflect, project, triggerEmergencyStop, updateRestrict]);

  const slashSuggestions = useMemo(() => input.startsWith("/") ? commands.filter((c) => c.slash.startsWith(input.trim().toLowerCase())) : [], [commands, input]);

  const sendPrompt = (text: string, agentOverride?: string, workflowType = "standard", modeOverride?: RoutingMode) => {
    if (!text.trim() || !wsRef.current) return;
    const trimmed = text.trim();
    if (trimmed.toLowerCase().startsWith("/goal ")) { void handleStartBackgroundGoal(trimmed.slice(6)); setInput(""); return; }
    if (trimmed.toLowerCase().startsWith("/self-upgrade ")) {
      const upgradeGoal = trimmed.slice(14).trim();
      setInput("");
      setBanner("Running isolated Git worktree self-upgrade & verification...");
      void fetch(`${API}/api/system/self-upgrade`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ goal: upgradeGoal, routing_mode: routingMode }),
      }).then(async (res) => {
        const body = await res.json().catch(() => ({}));
        if (res.ok) {
          setBanner(null);
          setApprovals((prev) => [...prev, { payload: body, status: "pending" }]);
        } else {
          setBanner(body.detail || "Self-upgrade verification failed");
        }
      });
      return;
    }
    const matchedCmd = commands.find((c) => c.slash === trimmed.toLowerCase());
    if (matchedCmd) { matchedCmd.run(); setInput(""); return; }
    setBanner(null);
    setVoiceState("thinking");
    setMessages((prev) => [...prev, { id: crypto.randomUUID(), role: "user", content: text }]);
    wsRef.current.send(JSON.stringify({ message: text, agent_slug: agentOverride || selectedAgent, routing_mode: modeOverride || routingMode, workflow_type: workflowType, project_id: project?.workspace_slug ?? "default" }));
    setInput("");
  };

  const handleApproval = async (request: ToolApprovalPayload, approved: boolean, reason?: string) => {
    setApprovals((prev) => prev.map((a) => (a.payload.tool_call_id === request.tool_call_id ? { ...a, status: approved ? "approved" : "rejected" } : a)));
    if (request.tool_name === "self_upgrade_code") {
      const res = await fetch(`${API}/api/system/self-upgrade/apply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ proposal_id: request.proposal_id || request.tool_call_id, approved, reason: reason || "" }),
      });
      if (res.ok) {
        const data = await res.json();
        if (data.restart_required) {
          setBanner("Verified code upgrade merged to main. Restart uvicorn cleanly to load updated backend code.");
        }
      }
      return;
    }
    if (request.tool_name === "update_agent_config") {
      const slug = String(request.args.agent_slug || selectedAgent);
      await fetch(`${API}/api/agents/${slug}/apply-improvement`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ proposal_id: request.proposal_id || request.tool_call_id, approved, reason: reason || "" }),
      });
      if (approved) void refreshAgents();
      return;
    }
    wsRef.current?.send(JSON.stringify({ type: "approval_response", tool_call_id: request.tool_call_id, approved, reason }));
  };

  const goalIsActive = activeGoal?.status === "running" || activeGoal?.status === "paused";
  const restrictOptions: { level: RestrictLevel; label: string; activeCls: string }[] = [
    { level: 0, label: "Locked", activeCls: "bg-rose-600 text-white" },
    { level: 1, label: "Supervised", activeCls: "bg-amber-600 text-white" },
    { level: 2, label: "Auto", activeCls: "bg-emerald-600 text-white" },
  ];

  return (
    <div className="flex h-screen bg-slate-950 text-slate-100">
      <ThreadSidebar threads={threads} activeThreadId={activeThreadId} collapsed={sidebarCollapsed} onToggleCollapse={() => setSidebarCollapsed((p) => !p)} onSelectThread={setActiveThreadId} onNewThread={() => void handleNewThread()} onDeleteThread={(id) => void handleDeleteThread(id)} />
      <main className="flex min-w-0 flex-1 flex-col">
        {/* Clean 2-Row Cursor/Linear Top Control Bar */}
        <header className="border-b border-slate-800/90 bg-slate-950/95 px-4 py-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="flex items-center gap-1.5 rounded-md bg-indigo-500/15 px-2.5 py-1 text-xs font-bold tracking-tight text-indigo-200">
                <span className="h-2 w-2 rounded-full bg-emerald-400" />
                Arison <span className="font-normal text-slate-400">OS</span>
              </span>
              <span className="hidden rounded bg-slate-900 px-2 py-1 font-mono text-[11px] text-slate-400 md:inline">
                {project?.workspace_slug ?? "default"}
              </span>
              <AgentSwitcher agents={agents} selectedSlug={selectedAgent} onChange={setSelectedAgent} />
              <button
                type="button"
                disabled={reflecting}
                title="Analyze failures & propose YAML upgrade"
                onClick={() => void handleReflect()}
                className="rounded-lg border border-violet-500/40 bg-violet-500/15 px-2.5 py-1 text-xs font-medium text-violet-200 hover:bg-violet-500/25 disabled:opacity-50"
              >
                {reflecting ? "Reflecting..." : "Reflect"}
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div role="radiogroup" aria-label="Restrict Index" className="inline-flex rounded-lg border border-slate-700/80 bg-slate-900 p-0.5">
                {restrictOptions.map((opt) => (
                  <button
                    key={opt.level}
                    type="button"
                    role="radio"
                    aria-checked={restrictIndex === opt.level}
                    onClick={() => void updateRestrict(opt.level)}
                    className={`rounded-md px-2 py-1 text-[11px] font-semibold transition ${restrictIndex === opt.level ? opt.activeCls : "text-slate-400 hover:text-slate-200"}`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                title="Emergency Stop (Ctrl+Shift+X)"
                onClick={() => void triggerEmergencyStop()}
                className={`rounded-lg bg-rose-600 px-3 py-1 text-xs font-bold tracking-wide text-white hover:bg-rose-500 ${goalIsActive ? "animate-pulse ring-2 ring-rose-400/70" : ""}`}
              >
                STOP
              </button>
            </div>
          </div>

          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/60 pt-2">
            <div className="flex flex-wrap items-center gap-2">
              <RoutingModeToggle mode={routingMode} onChange={setRoutingMode} />
              <ModelVramPill routingMode={routingMode} apiBaseUrl={API} />
            </div>
            <div className="flex items-center gap-2">
              <button type="button" onClick={() => setConnectorsOpen(true)} className="rounded-md border border-indigo-500/40 bg-indigo-500/10 px-2.5 py-0.5 text-[11px] font-medium text-indigo-200 hover:bg-indigo-500/20">Connectors</button>
              <button type="button" onClick={() => setPaletteOpen(true)} className="rounded-md border border-slate-700/80 bg-slate-900 px-2 py-0.5 font-mono text-[11px] text-slate-300 hover:text-white">Ctrl+K</button>
              <button type="button" onClick={() => setDrawerOpen((p) => !p)} className="rounded-md border border-slate-700/80 bg-slate-900 px-2.5 py-0.5 text-[11px] text-slate-300 hover:text-white">{drawerOpen ? "Hide Drawer" : "Workspace"}</button>
            </div>
          </div>
        </header>

        {(healthBanner || wsStatus !== "connected") && (
          <div role="status" className={`flex items-center justify-between border-b px-4 py-1.5 text-xs ${healthBanner?.level === "amber" && wsStatus === "connected" ? "border-amber-500/30 bg-amber-950/50 text-amber-200" : "border-rose-500/30 bg-rose-950/50 text-rose-200"}`}>
            <span>
              {wsStatus !== "connected" ? "WebSocket disconnected — reconnecting automatically..." : healthBanner?.text}
            </span>
            <div className="flex items-center gap-2">
              <button type="button" onClick={() => setWsEpoch((e) => e + 1)} className="rounded border border-current/40 px-2 py-0.5 text-[11px] font-semibold hover:bg-white/10">
                Reconnect
              </button>
              {healthBanner && (
                <button type="button" onClick={() => setHealthBanner(null)} className="px-1 hover:text-white">×</button>
              )}
            </div>
          </div>
        )}

        {banner && (
          <div role="alert" className="flex items-center justify-between border-b border-rose-500/30 bg-rose-950/50 px-4 py-2 text-xs text-rose-200">
            <span>{banner}</span>
            <button type="button" onClick={() => setBanner(null)} className="text-rose-300 hover:text-white">×</button>
          </div>
        )}

        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {messages.length === 0 && (
            <div className="mx-auto mt-14 max-w-xl rounded-2xl border border-slate-800 bg-slate-900/60 p-8 text-center">
              <h1 className="text-xl font-semibold tracking-tight text-slate-100">Arison is ready</h1>
              <p className="mt-1.5 text-xs text-slate-400">Local-first AI workstation · Ctrl+K for commands · Ctrl+Shift+X for Emergency Stop</p>
              <div className="mt-6 grid grid-cols-1 gap-2 sm:grid-cols-2">
                <button type="button" onClick={() => setInput("/goal ")} className="rounded-xl border border-slate-700/80 bg-slate-900 px-3.5 py-2.5 text-left text-xs text-slate-200 hover:border-indigo-500">
                  <div className="font-semibold text-indigo-300">Run Background Goal</div>
                  <div className="mt-0.5 text-[11px] text-slate-400">Decompose &amp; execute inside workspace</div>
                </button>
                <button type="button" onClick={() => void handleReflect()} className="rounded-xl border border-slate-700/80 bg-slate-900 px-3.5 py-2.5 text-left text-xs text-slate-200 hover:border-violet-500">
                  <div className="font-semibold text-violet-300">Reflect &amp; Improve Agent</div>
                  <div className="mt-0.5 text-[11px] text-slate-400">Review audit logs &amp; propose YAML diff</div>
                </button>
                <button type="button" onClick={() => { if (project) void fetch(`${API}/api/projects/${project.id}/docs/index-workspace`, { method: "POST" }); }} className="rounded-xl border border-slate-700/80 bg-slate-900 px-3.5 py-2.5 text-left text-xs text-slate-200 hover:border-emerald-500">
                  <div className="font-semibold text-emerald-300">Index Workspace Docs</div>
                  <div className="mt-0.5 text-[11px] text-slate-400">CPU embed into Neon pgvector</div>
                </button>
                <button type="button" onClick={() => setAutoSpeak((p) => !p)} className="rounded-xl border border-slate-700/80 bg-slate-900 px-3.5 py-2.5 text-left text-xs text-slate-200 hover:border-sky-500">
                  <div className="font-semibold text-sky-300">Voice Mode</div>
                  <div className="mt-0.5 text-[11px] text-slate-400">Toggle mic + Auto-Speak ({autoSpeak ? "ON" : "OFF"})</div>
                </button>
              </div>
            </div>
          )}

          {messages.map((m) => (
            <div key={m.id} className={`rounded-xl px-4 py-3 text-sm ${m.role === "user" ? "ml-auto max-w-2xl border border-indigo-500/30 bg-indigo-600/20" : "max-w-3xl border border-slate-800 bg-slate-900"}`}>
              {m.trace && <ExecutionTracePill trace={m.trace} />}
              <p className="whitespace-pre-wrap">{m.content.replace(/\[MEDIA_ASSET:[^\]]+\]/g, "").trim()}</p>
              {extractMediaAssets(m.content).map((asset, idx) =>
                asset.kind === "image" ? (
                  <img key={idx} src={`${API}${asset.url}`} alt="Generated by Arison" className="mt-2 max-h-80 rounded-lg border border-slate-700 object-contain" />
                ) : (
                  <video key={idx} src={`${API}${asset.url}`} controls className="mt-2 max-h-80 rounded-lg border border-slate-700" />
                )
              )}
              {m.sources && !m.trace && <SourcesBadge sources={m.sources} />}
            </div>
          ))}

          {approvals.map((a) => (
            <ToolApprovalCard key={a.payload.tool_call_id} request={a.payload} status={a.status} onDecision={(req, ok, reason) => void handleApproval(req, ok, reason)} onInspectDiff={(req) => setActiveDiff(req)} />
          ))}
        </div>

        <footer className="relative border-t border-slate-800 p-3">
          <GoalQueueStrip goal={activeGoal} onPause={(id) => void fetch(`${API}/api/goals/${id}/pause`, { method: "POST" })} onCancel={(id) => void fetch(`${API}/api/goals/${id}/cancel`, { method: "POST" })} />
          <ParallelTasksStrip tasks={parallelTasks} selectedTaskId={selectedSubAgent?.id ?? null} onSelectTask={(task) => { setSelectedSubAgent(task); setDrawerOpen(true); }} />
          {slashSuggestions.length > 0 && <div className="mb-2 flex flex-wrap gap-1.5 rounded-lg border border-slate-700 bg-slate-900 p-2">{slashSuggestions.map((cmd) => <button key={cmd.id} type="button" onClick={() => { cmd.run(); setInput(""); }} className="rounded bg-slate-800 px-2.5 py-1 font-mono text-xs text-indigo-300 hover:bg-indigo-600 hover:text-white">{cmd.slash} <span className="font-sans text-slate-400">({cmd.label})</span></button>)}</div>}
          <div className="flex flex-wrap items-center gap-2">
            <VoiceControls
              apiBaseUrl={API}
              voiceState={voiceState}
              autoSpeak={autoSpeak}
              onVoiceStateChange={setVoiceState}
              onToggleAutoSpeak={() => setAutoSpeak((p) => !p)}
              onStopAudio={stopAudio}
              onTranscript={(text) => setInput((prev) => (prev ? `${prev} ${text}` : text))}
            />
            <input value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => e.key === "Enter" && sendPrompt(input)} placeholder="Ask Arison..." className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none" />
            <button type="button" onClick={() => sendPrompt(input)} className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-500">Send</button>
          </div>
        </footer>
      </main>
      {drawerOpen && project && <div className="hidden w-80 lg:block"><WorkspaceDrawer projectId={project.id} selectedSubAgent={selectedSubAgent} apiBaseUrl={API} /></div>}
      <CommandPalette open={paletteOpen} commands={commands} onClose={() => setPaletteOpen(false)} />
      <ConnectorsDrawer open={connectorsOpen} restrictIndex={restrictIndex} apiBaseUrl={API} onClose={() => setConnectorsOpen(false)} onReloaded={() => void refreshAgents()} />
      <DiffDrawer approval={activeDiff} onClose={() => setActiveDiff(null)} onDecision={(req, ok) => void handleApproval(req, ok)} />
    </div>
  );
};
