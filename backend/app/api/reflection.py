from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.loader import ConfigLoadError
from app.llm.cloud_router import RoutingMode
from app.orchestrator.self_upgrade import (
    SelfUpgradeError,
    SelfUpgradeSecurityError,
    SelfUpgradeVerificationError,
)

router = APIRouter(prefix="/api/agents", tags=["reflection"])
self_upgrade_router = APIRouter(prefix="/api/system/self-upgrade", tags=["self-upgrade"])


class ReflectRequest(BaseModel):
    routing_mode: RoutingMode = "hybrid_auto"


class ApplyImprovementRequest(BaseModel):
    proposal_id: str
    approved: bool
    reason: str = ""


class SelfUpgradeRequest(BaseModel):
    goal: str = Field(min_length=5)
    routing_mode: RoutingMode = "hybrid_auto"


class ApplySelfUpgradeRequest(BaseModel):
    proposal_id: str
    approved: bool
    reason: str = ""


@router.post("/{agent_slug}/reflect")
async def reflect_on_agent(request: Request, agent_slug: str, body: ReflectRequest | None = None) -> dict[str, Any]:
    mode: RoutingMode = body.routing_mode if body else "hybrid_auto"
    async with request.app.state.session_factory() as session:
        try:
            proposal = await request.app.state.reflection.propose_improvement(session, agent_slug, mode)
        except ConfigLoadError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    return proposal.to_card_payload()


@router.post("/{agent_slug}/apply-improvement")
async def apply_agent_improvement(request: Request, agent_slug: str, body: ApplyImprovementRequest) -> dict[str, Any]:
    async with request.app.state.session_factory() as session:
        try:
            return await request.app.state.reflection.apply_improvement(session, agent_slug, body.proposal_id, body.approved, body.reason)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@self_upgrade_router.post("")
async def propose_self_upgrade(request: Request, body: SelfUpgradeRequest) -> dict[str, Any]:
    try:
        proposal = await request.app.state.self_upgrade.propose_upgrade(body.goal, body.routing_mode)
    except SelfUpgradeSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except SelfUpgradeVerificationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SelfUpgradeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return proposal.to_card_payload()


@self_upgrade_router.post("/apply")
async def apply_self_upgrade(request: Request, body: ApplySelfUpgradeRequest) -> dict[str, Any]:
    async with request.app.state.session_factory() as session:
        try:
            return await request.app.state.self_upgrade.apply_decision(session, body.proposal_id, body.approved, body.reason)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except SelfUpgradeSecurityError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except SelfUpgradeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
