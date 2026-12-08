import type { RetrievedSource } from "./knowledge";

export type RestrictLevel = 0 | 1 | 2;
export type ApprovalStatus = "pending" | "approved" | "rejected";
export type RoutingMode = "local_only" | "hybrid_auto" | "cloud_parallel";
export type VoiceState = "idle" | "listening" | "thinking" | "speaking";

export interface AgentSummary {
  slug: string;
  name: string;
  role: string;
  default_model: string;
  allowed_tools: string[];
}

export interface ToolApprovalPayload {
  type: "approval_required";
  tool_call_id: string;
  proposal_id?: string;
  tool_name: string;
  target: string;
  preview: string;
  rationale?: string;
  verification_summary?: string;
  args: Record<string, unknown>;
}

export interface ParallelTaskItem {
  id: string;
  label: string;
  role?: string;
  status: "queued" | "running" | "done" | "failed";
  output?: string;
}

export interface GoalStepItem {
  index: number;
  title: string;
  status: "queued" | "running" | "paused" | "done" | "failed" | "cancelled";
  summary: string;
}

export interface GoalItem {
  id: string;
  project_id: string;
  ui_thread_id: string;
  goal_thread_id: string;
  agent_slug: string;
  routing_mode: RoutingMode;
  goal: string;
  status: "running" | "yielded" | "paused" | "completed" | "stopped" | "failed";
  status_note?: string;
  pending_tool_call_id: string | null;
  steps: GoalStepItem[];
}

export interface ToolTraceEvent {
  tool_name: string;
  tier: "auto" | "approve" | "block";
  status: string;
  args: Record<string, unknown>;
}

export interface ExecutionTrace {
  model: string;
  route: "local" | "cloud";
  latency_ms: number;
  chunks_count: number;
  tools: ToolTraceEvent[];
  sources: RetrievedSource[];
}

export interface ThreadSummary {
  id: string;
  title: string;
  agent_slug: string;
  model_slug: string;
  updated_at: string;
}

export interface VramStatus {
  active_local_model: string | null;
  vram_gb: number;
  status: "hot" | "cold" | "offline";
}
