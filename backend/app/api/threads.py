from __future__ import annotations
import uuid
from typing import Any
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import delete, select
from app.db.models import Message, Project, Thread, User

router = APIRouter(prefix="/api/threads", tags=["threads"])


class CreateThreadRequest(BaseModel):
    title: str = "New Chat"
    agent_slug: str = "assistant"
    model_slug: str = "qwen3-4b"


@router.get("")
async def list_threads(request: Request) -> dict[str, Any]:
    async with request.app.state.session_factory() as session:
        rows = (await session.scalars(select(Thread).order_by(Thread.updated_at.desc()).limit(50))).all()
    return {"threads": [{"id": str(t.id), "title": t.title, "agent_slug": t.agent_slug, "model_slug": t.model_slug, "updated_at": t.updated_at.isoformat()} for t in rows]}


@router.post("")
async def create_thread(request: Request, body: CreateThreadRequest) -> dict[str, Any]:
    settings = request.app.state.settings
    async with request.app.state.session_factory() as session:
        user = await session.scalar(select(User).where(User.email == "local@arison.os"))
        if user is None:
            user = User(email="local@arison.os", display_name="Local Owner")
            session.add(user)
            await session.flush()
        project = await session.scalar(select(Project).where(Project.user_id == user.id, Project.name == "Default Workspace"))
        if project is None:
            default_path = (settings.workspace_dir / "default").resolve()
            default_path.mkdir(parents=True, exist_ok=True)
            project = Project(user_id=user.id, name="Default Workspace", workspace_path=str(default_path))
            session.add(project)
            await session.flush()
        thread = Thread(project_id=project.id, user_id=user.id, agent_slug=body.agent_slug, model_slug=body.model_slug, title=body.title)
        session.add(thread)
        await session.commit()
        await session.refresh(thread)
        return {"id": str(thread.id), "title": thread.title, "agent_slug": thread.agent_slug, "model_slug": thread.model_slug, "updated_at": thread.updated_at.isoformat()}


@router.get("/{thread_id}/messages")
async def get_thread_messages(request: Request, thread_id: uuid.UUID) -> dict[str, Any]:
    async with request.app.state.session_factory() as session:
        rows = (await session.scalars(select(Message).where(Message.thread_id == thread_id).order_by(Message.created_at.asc()))).all()
    return {"messages": [{"id": str(m.id), "role": m.role, "content": m.content, "model_used": m.model_used, "created_at": m.created_at.isoformat()} for m in rows if m.role in ("user", "assistant")]}


@router.delete("/{thread_id}")
async def delete_thread(request: Request, thread_id: uuid.UUID) -> dict[str, str]:
    async with request.app.state.session_factory() as session:
        res = await session.execute(delete(Thread).where(Thread.id == thread_id))
        await session.commit()
    if res.rowcount == 0:
        raise HTTPException(status_code=404, detail="Thread not found")
    return {"status": "deleted", "id": str(thread_id)}
