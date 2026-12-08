from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import AIMessageChunk, HumanMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.docs import router as docs_router
from app.api.goals import router as goals_router
from app.api.reflection import router as reflection_router, self_upgrade_router
from app.api.threads import router as threads_router
from app.api.voice import router as voice_router
from app.api.workspace import router as workspace_router
from app.core.loader import ConfigLoadError, ConfigRegistry
from app.db.models import AuditLog, Message, Project, Thread, User
from app.db.neon import create_neon_engine, create_session_factory, init_db
from app.llm.cloud_router import HybridModelRouter, RoutingMode
from app.orchestrator.autonomous import AutonomousGoalRunner
from app.orchestrator.graph import build_orchestrator_graph
from app.orchestrator.reflection import ReflectionEngine
from app.orchestrator.self_upgrade import SelfUpgradeEngine
from app.rag.embedder import LocalCpuEmbedder
from app.tools.host_bridge import HostBridge, load_host_access_config
from app.tools.mcp_client import McpPluginManager
from app.tools.sandbox import load_policy_config
from app.voice.stt_whisper import LocalWhisperSTT
from app.voice.tts_piper import LocalPiperTTS

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_WORKSPACE_SLUG = "default"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_DIR / ".env", env_file_encoding="utf-8", extra="ignore")
    database_url: str
    ollama_base_url: str = "http://localhost:11434"
    configs_dir: Path = ROOT_DIR / "configs"
    workspace_dir: Path = ROOT_DIR / "workspace"
    piper_model_path: Path = ROOT_DIR / "models" / "en_US-lessac-medium.onnx"


class ChatWsRequest(BaseModel):
    message: str = Field(min_length=1)
    agent_slug: str = "assistant"
    model_slug: str | None = None
    routing_mode: RoutingMode = "hybrid_auto"
    workflow_type: str = "standard"
    project_id: str = DEFAULT_WORKSPACE_SLUG


class RestrictRequest(BaseModel):
    restrict_index: Literal[0, 1, 2]


async def ensure_default_project(session: AsyncSession, workspace_dir: Path) -> tuple[User, Project]:
    user = await session.scalar(select(User).where(User.email == "local@arison.os"))
    if user is None:
        user = User(email="local@arison.os", display_name="Local Owner")
        session.add(user)
        await session.flush()
    default_path = (workspace_dir / DEFAULT_WORKSPACE_SLUG).resolve()
    default_path.mkdir(parents=True, exist_ok=True)
    project = await session.scalar(select(Project).where(Project.user_id == user.id, Project.name == "Default Workspace"))
    if project is None:
        project = Project(user_id=user.id, name="Default Workspace", workspace_path=str(default_path))
        session.add(project)
        await session.flush()
    elif project.workspace_path != str(default_path):
        project.workspace_path = str(default_path)
        await session.flush()
    return user, project


async def ensure_thread(session: AsyncSession, thread_id: uuid.UUID, agent_slug: str, model_slug: str, workspace_dir: Path) -> Thread:
    existing = await session.get(Thread, thread_id)
    if existing is not None:
        return existing
    user, project = await ensure_default_project(session, workspace_dir)
    thread = Thread(id=thread_id, project_id=project.id, user_id=user.id, agent_slug=agent_slug, model_slug=model_slug)
    session.add(thread)
    await session.flush()
    return thread


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()  # type: ignore[call-arg]
    (settings.workspace_dir / DEFAULT_WORKSPACE_SLUG).mkdir(parents=True, exist_ok=True)
    engine = create_neon_engine(settings.database_url)
    await init_db(engine)
    session_factory = create_session_factory(engine)
    registry = ConfigRegistry(settings.configs_dir)
    policy = load_policy_config(settings.configs_dir / "policies.yaml")
    host_cfg = load_host_access_config(settings.configs_dir / "host_access.yaml")
    mcp_manager = McpPluginManager(settings.configs_dir / "mcp_servers.yaml")
    await mcp_manager.reload()

    embedder = LocalCpuEmbedder(base_url=settings.ollama_base_url)
    router = HybridModelRouter()

    pg_pool = AsyncConnectionPool(conninfo=settings.database_url, max_size=5, kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}, open=False)
    await pg_pool.open()
    checkpointer = AsyncPostgresSaver(pg_pool)
    await checkpointer.setup()

    active_sockets: dict[str, set[WebSocket]] = {}

    async def broadcast_to_thread(thread_id: str, payload: dict[str, Any]) -> None:
        for sock in list(active_sockets.get(thread_id, set())):
            try:
                await sock.send_json(payload)
            except Exception:
                active_sockets.get(thread_id, set()).discard(sock)

    async def broadcast_all(payload: dict[str, Any]) -> None:
        for tid in list(active_sockets.keys()):
            await broadcast_to_thread(tid, payload)

    app.state.restrict_index = 1
    host_bridge = HostBridge(host_cfg, get_restrict_index=lambda: int(app.state.restrict_index))

    graph = build_orchestrator_graph(
        checkpointer=checkpointer,
        registry=registry,
        policy=policy,
        workspace_dir=settings.workspace_dir,
        session_factory=session_factory,
        embedder=embedder,
        router=router,
        default_ollama_url=settings.ollama_base_url,
        get_restrict_index=lambda: int(app.state.restrict_index),
        host_bridge=host_bridge,
        mcp_manager=mcp_manager,
    )

    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.registry = registry
    app.state.policy = policy
    app.state.host_bridge = host_bridge
    app.state.mcp_manager = mcp_manager
    app.state.embedder = embedder
    app.state.stt = LocalWhisperSTT()
    app.state.tts = LocalPiperTTS(settings.piper_model_path)
    app.state.active_sockets = active_sockets
    app.state.broadcast_all = broadcast_all
    app.state.graph = graph
    app.state.goal_runner = AutonomousGoalRunner(
        graph=graph,
        router=router,
        ollama_base_url=settings.ollama_base_url,
        get_restrict_index=lambda: int(app.state.restrict_index),
        broadcast_to_thread=broadcast_to_thread,
    )
    app.state.reflection = ReflectionEngine(registry, router, settings.ollama_base_url)
    app.state.self_upgrade = SelfUpgradeEngine(ROOT_DIR, router, lambda: int(app.state.restrict_index))

    try:
        yield
    finally:
        await app.state.goal_runner.emergency_stop_all()
        await pg_pool.close()
        await engine.dispose()


app = FastAPI(title="Arison OS", version="2.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:8000", "http://localhost:8000"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(docs_router)
app.include_router(goals_router)
app.include_router(reflection_router)
app.include_router(self_upgrade_router)
app.include_router(threads_router)
app.include_router(voice_router)
app.include_router(workspace_router)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "brand": "Arison OS",
        "restrict_index": app.state.restrict_index,
        "agents": list(app.state.registry.agents.keys()),
        "models": list(app.state.registry.models.keys()),
        "mcp_tools": list(app.state.mcp_manager.discovered_tools.keys()),
    }


@app.get("/api/system/connectors")
async def get_system_connectors() -> dict[str, Any]:
    host_cfg = app.state.host_bridge._config
    return {
        "mcp_servers": [
            {"name": s.name, "transport": s.transport, "enabled": s.enabled}
            for s in app.state.mcp_manager.servers
        ],
        "discovered_tools": [
            {
                "qualified_name": t.qualified_name,
                "server_name": t.server_name,
                "tool_name": t.tool_name,
                "description": t.description,
            }
            for t in app.state.mcp_manager.discovered_tools.values()
        ],
        "host_access": {
            "enabled": host_cfg.enabled,
            "allowed_directories": list(host_cfg.allowed_directories),
            "allowed_apps": list(host_cfg.allowed_apps),
            "blocked_directories": list(host_cfg.blocked_directories),
        },
        "restrict_index": int(app.state.restrict_index),
    }


@app.get("/api/system/restrict")
async def get_restrict_index() -> dict[str, int]:
    return {"restrict_index": int(app.state.restrict_index)}


@app.post("/api/system/restrict")
async def set_restrict_index(body: RestrictRequest) -> dict[str, int]:
    app.state.restrict_index = body.restrict_index
    await app.state.broadcast_all({"type": "restrict_updated", "restrict_index": body.restrict_index})
    return {"restrict_index": body.restrict_index}


@app.post("/api/system/emergency-stop")
async def emergency_stop() -> dict[str, Any]:
    cancelled = await app.state.goal_runner.emergency_stop_all()
    app.state.restrict_index = 0
    async with app.state.session_factory() as session:
        session.add(AuditLog(thread_id=None, tool_name="emergency_stop", tier="block", status="executed", payload={"cancelled_goals": cancelled}, result_summary="Emergency Kill-Switch activated; Restrict Index set to 0 (Locked)"))
        await session.commit()
    await app.state.broadcast_all({"type": "emergency_stopped", "restrict_index": 0, "cancelled_goals": cancelled})
    return {"status": "emergency_stopped", "restrict_index": 0, "cancelled_goals": cancelled}


@app.get("/api/projects/default")
async def get_default_project() -> dict[str, str]:
    async with app.state.session_factory() as session:
        _user, project = await ensure_default_project(session, app.state.settings.workspace_dir)
        await session.commit()
    return {"id": str(project.id), "name": project.name, "workspace_slug": DEFAULT_WORKSPACE_SLUG, "workspace_path": project.workspace_path}


@app.get("/api/agents")
async def list_agents() -> dict[str, Any]:
    return {"agents": [{"slug": a.slug, "name": a.name, "role": a.role, "default_model": a.default_model, "allowed_tools": list(a.allowed_tools)} for a in app.state.registry.agents.values()]}


@app.get("/api/models/status")
async def model_vram_status() -> dict[str, Any]:
    base_url = app.state.settings.ollama_base_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{base_url}/api/ps")
            resp.raise_for_status()
            models = resp.json().get("models", [])
    except (httpx.HTTPError, ValueError):
        return {"active_local_model": None, "vram_gb": 0.0, "status": "offline"}
    if not models:
        return {"active_local_model": None, "vram_gb": 0.0, "status": "cold"}
    first = models[0]
    vram_bytes = float(first.get("size_vram") or first.get("size") or 0)
    return {"active_local_model": str(first.get("name", "")), "vram_gb": round(vram_bytes / (1024**3), 2), "status": "hot"}


@app.post("/api/models/unload")
async def unload_vram_models() -> dict[str, Any]:
    base_url = app.state.settings.ollama_base_url.rstrip("/")
    unloaded: list[str] = []
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            ps_resp = await client.get(f"{base_url}/api/ps")
            ps_resp.raise_for_status()
            for item in ps_resp.json().get("models", []):
                name = str(item.get("name", ""))
                if not name:
                    continue
                await client.post(f"{base_url}/api/generate", json={"model": name, "keep_alive": 0})
                unloaded.append(name)
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=f"Ollama unload failed: {exc}") from exc
    return {"unloaded": unloaded, "status": "cold"}


@app.post("/api/configs/reload")
async def reload_configs() -> dict[str, Any]:
    try:
        app.state.registry.reload()
        mcp_tools = await app.state.mcp_manager.reload()
    except ConfigLoadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "status": "reloaded",
        "agents": list(app.state.registry.agents.keys()),
        "models": list(app.state.registry.models.keys()),
        "mcp_tools": [t.qualified_name for t in mcp_tools],
    }


async def _stream_graph_turn(websocket: WebSocket, graph: Any, graph_input: Any, config: dict[str, Any], default_model: str) -> tuple[str, bool, dict[str, Any]]:
    started = time.perf_counter()
    chunks: list[str] = []
    trace_sources: list[dict[str, Any]] = []
    trace_tools: list[dict[str, Any]] = []
    model_used = default_model
    route_target = "local"
    async for mode, data in graph.astream(graph_input, config=config, stream_mode=["messages", "updates"]):
        if mode == "messages":
            chunk, _meta = data
            if isinstance(chunk, AIMessageChunk) and isinstance(chunk.content, str) and chunk.content:
                chunks.append(chunk.content)
                await websocket.send_json({"type": "token", "content": chunk.content})
        elif mode == "updates" and isinstance(data, dict):
            if "rag_retrieve" in data:
                trace_sources = data["rag_retrieve"].get("retrieved_sources", [])
                if trace_sources:
                    await websocket.send_json({"type": "sources", "sources": trace_sources})
            if "agent" in data:
                model_used = str(data["agent"].get("active_model_used") or model_used)
                route_target = str(data["agent"].get("active_route_target") or route_target)
                msgs = data["agent"].get("messages", [])
                if msgs and not chunks and isinstance(msgs[-1].content, str) and msgs[-1].content:
                    text = msgs[-1].content
                    chunks.append(text)
                    await websocket.send_json({"type": "token", "content": text})
            if "tool_gate" in data:
                trace_tools.extend(data["tool_gate"].get("tool_events", []))
            if "verify_workspace" in data:
                trace_tools.extend(data["verify_workspace"].get("tool_events", []))
            if "parallel_cloud" in data:
                model_used = str(data["parallel_cloud"].get("active_model_used") or "cloud-parallel")
                route_target = "cloud"
                tasks = data["parallel_cloud"].get("parallel_tasks", [])
                if tasks:
                    await websocket.send_json({"type": "parallel_status", "tasks": tasks})
                msgs = data["parallel_cloud"].get("messages", [])
                if msgs and not chunks:
                    text = str(msgs[-1].content)
                    chunks.append(text)
                    await websocket.send_json({"type": "token", "content": text})
            if "__interrupt__" in data:
                for item in data["__interrupt__"]:
                    await websocket.send_json(item.value)
                return "".join(chunks), True, {}
    return "".join(chunks), False, {"type": "trace", "model": model_used, "route": route_target, "latency_ms": int((time.perf_counter() - started) * 1000), "chunks_count": len(trace_sources), "tools": trace_tools, "sources": trace_sources}


@app.websocket("/ws/chat/{thread_id}")
async def websocket_chat(websocket: WebSocket, thread_id: str) -> None:
    await websocket.accept()
    try:
        parsed_thread_id = uuid.UUID(thread_id)
    except ValueError:
        await websocket.send_json({"type": "error", "detail": "Invalid UUID thread_id"})
        await websocket.close(code=1008)
        return

    active_sockets: dict[str, set[WebSocket]] = app.state.active_sockets
    active_sockets.setdefault(thread_id, set()).add(websocket)
    registry: ConfigRegistry = app.state.registry
    settings: Settings = app.state.settings
    session_factory = app.state.session_factory
    graph = app.state.graph
    goal_runner: AutonomousGoalRunner = app.state.goal_runner
    active_config: dict[str, Any] = {}

    try:
        while True:
            raw = await websocket.receive_json()
            if raw.get("type") == "approval_response":
                tool_call_id = str(raw.get("tool_call_id", ""))
                paused_goal_id = goal_runner.find_paused_goal_by_tool(tool_call_id)
                if paused_goal_id:
                    await goal_runner.resume_goal(paused_goal_id, bool(raw.get("approved", False)), str(raw.get("reason", "")))
                    continue
                if not active_config:
                    await websocket.send_json({"type": "error", "detail": "No paused run to resume"})
                    continue
                cmd = Command(resume={"approved": bool(raw.get("approved", False)), "reason": str(raw.get("reason", ""))})
                reply, paused, trace = await _stream_graph_turn(websocket, graph, cmd, active_config, str(active_config["configurable"]["model_slug"]))
                if not paused:
                    if trace:
                        await websocket.send_json(trace)
                    if reply:
                        async with session_factory() as session:
                            session.add(Message(thread_id=parsed_thread_id, role="assistant", content=reply, model_used=trace.get("model")))
                            await session.commit()
                    await websocket.send_json({"type": "done", "thread_id": str(parsed_thread_id), "reply": reply})
                continue

            await goal_runner.preempt_for_user("Paused — prioritizing your direct command")
            try:
                req = ChatWsRequest.model_validate(raw)
                agent = registry.get_agent(req.agent_slug)
                model_slug = req.model_slug or agent.default_model
                model_cfg = registry.get_model(model_slug)
            except (ValidationError, ConfigLoadError) as exc:
                await websocket.send_json({"type": "error", "detail": str(exc)})
                continue

            async with session_factory() as session:
                thread = await ensure_thread(session, parsed_thread_id, agent.slug, model_cfg.slug, settings.workspace_dir)
                if thread.title == "New Chat":
                    thread.title = req.message.strip()[:50]
                session.add(Message(thread_id=parsed_thread_id, role="user", content=req.message, model_used=model_cfg.model_name))
                await session.commit()
                project_uuid = str(thread.project_id)

            active_config = {"configurable": {"thread_id": str(parsed_thread_id), "agent_slug": agent.slug, "model_slug": model_cfg.slug, "project_id": req.project_id, "project_uuid": project_uuid, "restrict_index": int(app.state.restrict_index)}}
            graph_input = {"messages": [HumanMessage(content=req.message)], "routing_mode": req.routing_mode, "workflow_type": req.workflow_type, "verify_retries": 0, "needs_verification": False, "parallel_tasks": [], "tool_events": [], "active_model_used": model_cfg.model_name, "active_route_target": "local", "shared_contract": ""}
            reply, paused, trace = await _stream_graph_turn(websocket, graph, graph_input, active_config, model_cfg.model_name)
            if not paused:
                if trace:
                    await websocket.send_json(trace)
                if reply:
                    async with session_factory() as session:
                        session.add(Message(thread_id=parsed_thread_id, role="assistant", content=reply, model_used=trace.get("model", model_cfg.model_name)))
                        await session.commit()
                await websocket.send_json({"type": "done", "thread_id": str(parsed_thread_id), "model": trace.get("model", model_cfg.model_name), "reply": reply})
    except WebSocketDisconnect:
        return
    finally:
        active_sockets.get(thread_id, set()).discard(websocket)

# --- Native Desktop / Production Static UI Serving ---
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
if FRONTEND_DIST.is_dir():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa_fallback(full_path: str) -> FileResponse:
        if full_path.startswith(("api/", "ws/")) or full_path == "health":
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (FRONTEND_DIST / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(FRONTEND_DIST.resolve()):
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
