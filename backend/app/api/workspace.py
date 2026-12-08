from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from app.db.models import Project
from app.tools.sandbox import SandboxSecurityError, WorkspaceSandbox

router = APIRouter(tags=["workspace"])


async def _get_sandbox(request: Request, project_id: uuid.UUID) -> WorkspaceSandbox:
    async with request.app.state.session_factory() as session:
        project = await session.get(Project, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
        slug = Path(project.workspace_path).name
    return WorkspaceSandbox(request.app.state.settings.workspace_dir, slug, request.app.state.policy, restrict_index=request.app.state.restrict_index)


@router.get("/api/projects/{project_id}/files")
async def list_workspace_files(request: Request, project_id: uuid.UUID) -> dict[str, Any]:
    sandbox = await _get_sandbox(request, project_id)
    files: list[dict[str, Any]] = []
    for item in sorted(sandbox.project_root.rglob("*")):
        if ".git" in item.parts or "__pycache__" in item.parts:
            continue
        rel = item.relative_to(sandbox.project_root).as_posix()
        files.append({"path": rel, "is_dir": item.is_dir(), "size": item.stat().st_size if item.is_file() else 0})
    return {"files": files[:300]}


@router.get("/api/projects/{project_id}/files/content")
async def get_workspace_file_content(request: Request, project_id: uuid.UUID, path: str = Query(..., min_length=1)) -> dict[str, str]:
    sandbox = await _get_sandbox(request, project_id)
    try:
        target = sandbox.resolve_path(path)
    except SandboxSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {path}")
    return {"path": path, "content": target.read_text(encoding="utf-8", errors="replace")}


@router.get("/api/projects/{project_slug}/assets/{filename}")
async def serve_generated_asset(request: Request, project_slug: str, filename: str) -> FileResponse:
    try:
        sandbox = WorkspaceSandbox(request.app.state.settings.workspace_dir, project_slug, request.app.state.policy, restrict_index=1)
        asset_path = sandbox.resolve_path(f"assets/{filename}")
    except SandboxSecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not asset_path.is_file():
        raise HTTPException(status_code=404, detail="Asset not found")
    return FileResponse(asset_path)
