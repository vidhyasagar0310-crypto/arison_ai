from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama
from langgraph.types import Command

from app.llm.cloud_router import CloudRoutingError, HybridModelRouter, RoutingMode

logger = logging.getLogger(__name__)

StepStatus = Literal["queued", "running", "paused", "done", "failed", "cancelled"]
GoalStatus = Literal["running", "yielded", "paused", "completed", "stopped", "failed"]
EventCallback = Callable[[str, dict[str, Any]], Awaitable[None]]


@dataclass
class GoalStep:
    index: int
    title: str
    status: StepStatus = "queued"
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"index": self.index, "title": self.title, "status": self.status, "summary": self.summary}


@dataclass
class GoalItem:
    id: str
    project_id: str
    project_uuid: str
    ui_thread_id: str
    goal_thread_id: str
    agent_slug: str
    routing_mode: RoutingMode
    goal: str
    status: GoalStatus = "running"
    status_note: str = ""
    steps: list[GoalStep] = field(default_factory=list)
    pending_tool_call_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "ui_thread_id": self.ui_thread_id,
            "goal_thread_id": self.goal_thread_id,
            "agent_slug": self.agent_slug,
            "routing_mode": self.routing_mode,
            "goal": self.goal,
            "status": self.status,
            "status_note": self.status_note,
            "pending_tool_call_id": self.pending_tool_call_id,
            "steps": [s.to_dict() for s in self.steps],
        }


class AutonomousGoalRunner:
    """Bounded asyncio background goal runner with restrict_index guard, user preemption, and kill-switch."""

    MAX_STEPS = 8
    MAX_WALL_SECONDS = 180.0

    def __init__(
        self,
        graph: Any,
        router: HybridModelRouter,
        ollama_base_url: str,
        get_restrict_index: Callable[[], int],
        broadcast_to_thread: EventCallback,
    ) -> None:
        self._graph = graph
        self._router = router
        self._ollama_base_url = ollama_base_url
        self._get_restrict_index = get_restrict_index
        self._broadcast = broadcast_to_thread
        self._goals: dict[str, GoalItem] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._resume_events: dict[str, asyncio.Event] = {}
        self._resume_decisions: dict[str, dict[str, Any]] = {}
        self._pause_flags: dict[str, bool] = {}

    def list_goals(self, project_id: str | None = None) -> list[dict[str, Any]]:
        runs = list(self._goals.values())
        if project_id:
            runs = [r for r in runs if r.project_id == project_id or r.project_uuid == project_id]
        return [r.to_dict() for r in reversed(runs)]

    def find_paused_goal_by_tool(self, tool_call_id: str) -> str | None:
        for goal_id, run in self._goals.items():
            if run.status == "paused" and run.pending_tool_call_id == tool_call_id:
                return goal_id
        return None

    async def _decompose_goal(self, goal: str, routing_mode: RoutingMode) -> list[str]:
        sys_prompt = "Decompose the goal into 3 to 6 concise, ordered executable sub-steps. One step per line, no numbering."
        decision = self._router.decide_route(routing_mode, goal, "qwen3:4b")
        raw = ""
        if decision.target == "cloud":
            try:
                raw = await self._router.complete_cloud(sys_prompt, goal, temperature=0.1)
            except CloudRoutingError as exc:
                logger.warning("Cloud goal decomposition failed; using local Ollama: %s", exc)
        if not raw:
            try:
                llm = ChatOllama(model="qwen3:4b", base_url=self._ollama_base_url, temperature=0.1, keep_alive="5m")
                resp = await llm.ainvoke([SystemMessage(content=sys_prompt), HumanMessage(content=goal)])
                raw = str(resp.content)
            except Exception as exc:
                logger.warning("Local decomposition fallback used: %s", exc)
        steps = [line.lstrip("0123456789.-•) ").strip() for line in raw.splitlines() if line.strip()]
        if len(steps) < 3:
            steps = [f"Inspect workspace for: {goal}", f"Implement updates for: {goal}", f"Verify results for: {goal}"]
        return steps[: self.MAX_STEPS]

    async def start_goal(self, *, project_id: str, project_uuid: str, ui_thread_id: str, agent_slug: str, routing_mode: RoutingMode, goal: str) -> GoalItem:
        if self._get_restrict_index() == 0:
            raise PermissionError("Restrict Index is 0 (Locked). Switch to Supervised (1) or Auto (2) to run goals.")

        goal_id = str(uuid.uuid4())
        goal_thread_id = str(uuid.uuid4())
        step_titles = await self._decompose_goal(goal, routing_mode)
        run = GoalItem(
            id=goal_id,
            project_id=project_id,
            project_uuid=project_uuid,
            ui_thread_id=ui_thread_id,
            goal_thread_id=goal_thread_id,
            agent_slug=agent_slug,
            routing_mode=routing_mode,
            goal=goal,
            steps=[GoalStep(index=i, title=title) for i, title in enumerate(step_titles, 1)],
        )
        self._goals[goal_id] = run
        self._resume_events[goal_id] = asyncio.Event()
        self._pause_flags[goal_id] = False
        await self._broadcast(ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})
        self._tasks[goal_id] = asyncio.create_task(self._execute_goal(run))
        return run

    async def preempt_for_user(self, note: str = "Paused — prioritizing your direct command") -> None:
        for goal_id, run in self._goals.items():
            if run.status == "running":
                self._pause_flags[goal_id] = True
                run.status = "yielded"
                run.status_note = note
                await self._broadcast(run.ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})

    async def pause_goal(self, goal_id: str) -> GoalItem | None:
        run = self._goals.get(goal_id)
        if run is None:
            return None
        self._pause_flags[goal_id] = True
        if run.status == "running":
            run.status = "paused"
            run.status_note = "Paused by user"
            await self._broadcast(run.ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})
        return run

    async def resume_goal(self, goal_id: str, approved: bool = True, reason: str = "") -> GoalItem | None:
        run = self._goals.get(goal_id)
        if run is None:
            return None
        if self._get_restrict_index() == 0:
            raise PermissionError("Cannot resume goal while Restrict Index is 0 (Locked).")
        self._pause_flags[goal_id] = False
        self._resume_decisions[goal_id] = {"approved": approved, "reason": reason}
        run.pending_tool_call_id = None
        run.status = "running"
        run.status_note = ""
        ev = self._resume_events.get(goal_id)
        if ev:
            ev.set()
        await self._broadcast(run.ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})
        return run

    async def cancel_goal(self, goal_id: str, note: str = "Cancelled by user") -> GoalItem | None:
        run = self._goals.get(goal_id)
        if run is None:
            return None
        run.status = "stopped"
        run.status_note = note
        for step in run.steps:
            if step.status in ("queued", "running", "paused"):
                step.status = "cancelled"
        task = self._tasks.get(goal_id)
        if task and not task.done():
            task.cancel()
        await self._broadcast(run.ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})
        return run

    async def emergency_stop_all(self) -> int:
        cancelled = 0
        for goal_id, run in list(self._goals.items()):
            if run.status in ("running", "paused", "yielded"):
                await self.cancel_goal(goal_id, note="Stopped by Emergency Kill-Switch")
                cancelled += 1
        return cancelled

    async def _execute_goal(self, run: GoalItem) -> None:
        started_at = time.monotonic()
        try:
            for step in run.steps[: self.MAX_STEPS]:
                if self._get_restrict_index() == 0:
                    run.status = "stopped"
                    run.status_note = "Aborted: Restrict Index dropped to 0 (Locked)"
                    step.status = "cancelled"
                    await self._broadcast(run.ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})
                    return

                if time.monotonic() - started_at > self.MAX_WALL_SECONDS:
                    run.status = "stopped"
                    run.status_note = f"Reached wall-time safety limit ({int(self.MAX_WALL_SECONDS)}s)"
                    await self._broadcast(run.ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})
                    return

                while self._pause_flags.get(run.id):
                    step.status = "paused"
                    await self._broadcast(run.ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})
                    ev = self._resume_events[run.id]
                    ev.clear()
                    await ev.wait()

                step.status = "running"
                await self._broadcast(run.ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})

                config = {
                    "configurable": {
                        "thread_id": run.goal_thread_id,
                        "agent_slug": run.agent_slug,
                        "model_slug": None,
                        "project_id": run.project_id,
                        "project_uuid": run.project_uuid,
                        "restrict_index": self._get_restrict_index(),
                    }
                }
                graph_input: Any = {
                    "messages": [HumanMessage(content=f"[Autonomous Step {step.index}/{len(run.steps)}] {step.title}")],
                    "routing_mode": run.routing_mode,
                    "workflow_type": "standard",
                    "verify_retries": 0,
                    "needs_verification": False,
                    "parallel_tasks": [],
                    "tool_events": [],
                    "active_model_used": "qwen3:4b",
                    "active_route_target": "local",
                    "shared_contract": "",
                }

                while True:
                    interrupted_payload: dict[str, Any] | None = None
                    last_reply = ""
                    async for mode, data in self._graph.astream(graph_input, config=config, stream_mode=["updates"]):
                        if mode == "updates" and isinstance(data, dict):
                            if "agent" in data and data["agent"].get("messages"):
                                last_reply = str(data["agent"]["messages"][-1].content)
                            if "__interrupt__" in data:
                                interrupted_payload = dict(data["__interrupt__"][0].value)
                                break

                    if interrupted_payload is not None:
                        step.status = "paused"
                        run.status = "paused"
                        run.status_note = "Paused on Tier 2 approval"
                        run.pending_tool_call_id = str(interrupted_payload.get("tool_call_id", ""))
                        await self._broadcast(run.ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})
                        await self._broadcast(run.ui_thread_id, interrupted_payload)
                        ev = self._resume_events[run.id]
                        ev.clear()
                        await ev.wait()
                        decision = self._resume_decisions.pop(run.id, {"approved": False, "reason": "Cancelled"})
                        step.status = "running"
                        graph_input = Command(resume=decision)
                        continue

                    step.status = "done"
                    step.summary = last_reply[:160]
                    await self._broadcast(run.ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})
                    break

            run.status = "completed"
            run.status_note = "All steps completed"
            await self._broadcast(run.ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})
        except asyncio.CancelledError:
            run.status = "stopped"
        except Exception as exc:
            logger.warning("Autonomous goal %s failed: %s", run.id, exc, exc_info=True)
            run.status = "failed"
            run.status_note = str(exc)[:140]
            await self._broadcast(run.ui_thread_id, {"type": "goal_status", "goal": run.to_dict()})
