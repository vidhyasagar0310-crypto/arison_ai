from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.db.models import Project
from app.llm.cloud_router import RoutingMode

router = APIRouter(tags=["goals"])


class StartGoalRequest(BaseModel):
    goal: str = Field(min_length=3)
    thread_id: str
    agent_slug: str = "coder"
    routing_mode: RoutingMode = "hybrid_auto"


@router.post("/api/projects/{project_id}/goals")
async def start_project_goal(request: Request, project_id: uuid.UUID, body: StartGoalRequest) -> dict[str, Any]:
    if request.app.state.restrict_index == 0:
        raise HTTPException(status_code=403, detail="Restrict Index is 0 (Locked). Background goals are blocked.")
    async with request.app.state.session_factory() as session:
        project = await session.get(Project, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        workspace_slug = Path(project.workspace_path).name
    try:
        run = await request.app.state.goal_runner.start_goal(
            project_id=workspace_slug,
            project_uuid=str(project_id),
            ui_thread_id=body.thread_id,
            agent_slug=body.agent_slug,
            routing_mode=body.routing_mode,
            goal=body.goal,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"goal": run.to_dict()}


@router.get("/api/projects/{project_id}/goals")
async def list_project_goals(request: Request, project_id: uuid.UUID) -> dict[str, Any]:
    return {"goals": request.app.state.goal_runner.list_goals(str(project_id))}


@router.post("/api/goals/{goal_id}/pause")
async def pause_goal(request: Request, goal_id: str) -> dict[str, Any]:
    run = await request.app.state.goal_runner.pause_goal(goal_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Goal not found")
    return {"goal": run.to_dict()}


@router.post("/api/goals/{goal_id}/cancel")
async def cancel_goal(request: Request, goal_id: str) -> dict[str, Any]:
    run = await request.app.state.goal_runner.cancel_goal(goal_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Goal not found")
    return {"goal": run.to_dict()}
