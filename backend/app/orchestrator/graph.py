from __future__ import annotations

import asyncio
import logging
import operator
import os
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langchain_ollama import ChatOllama
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.loader import ConfigRegistry
from app.db.models import AuditLog
from app.llm.cloud_router import CloudRoutingError, HybridModelRouter, RoutingMode
from app.rag.embedder import LocalCpuEmbedder
from app.rag.retriever import extract_and_save_project_memory, retrieve_project_context
from app.tools import fs_tool, git_tool, media_tool, search, shell_tool, web_fetch
from app.tools.host_bridge import HostAccessError, HostBridge
from app.tools.mcp_client import McpPluginManager
from app.tools.sandbox import PolicyConfig, SandboxSecurityError, WorkspaceSandbox

logger = logging.getLogger(__name__)


class AssistantState(MessagesState):
    retrieved_sources: list[dict[str, Any]]
    routing_mode: RoutingMode
    workflow_type: str
    shared_contract: str
    parallel_tasks: Annotated[list[dict[str, Any]], operator.add]
    tool_events: Annotated[list[dict[str, Any]], operator.add]
    active_model_used: str
    active_route_target: str
    verify_retries: int
    needs_verification: bool


class ListFilesArgs(BaseModel):
    path: str = Field(default=".")


class ReadFileArgs(BaseModel):
    path: str


class WriteFileArgs(BaseModel):
    path: str
    content: str


class EditFileArgs(BaseModel):
    path: str
    old_text: str
    new_text: str


class EmptyArgs(BaseModel):
    pass


class GitDiffArgs(BaseModel):
    path: str | None = None


class GitCommitArgs(BaseModel):
    message: str


class RunTerminalArgs(BaseModel):
    command: str


class WebSearchArgs(BaseModel):
    query: str = Field(description="Search query string")
    max_results: int = Field(default=5, ge=1, le=10)


class FetchUrlArgs(BaseModel):
    url: str = Field(description="HTTP/HTTPS URL to fetch as clean Markdown")


class HostDirArgs(BaseModel):
    directory: str = Field(description="Allowlisted host directory (e.g. ~/Documents)")


class HostFileArgs(BaseModel):
    path: str = Field(description="Allowlisted host file path")


class HostWriteArgs(BaseModel):
    path: str
    content: str


class LaunchAppArgs(BaseModel):
    app_name: str = Field(description="Allowlisted app name (e.g. code, chrome, explorer)")
    args: list[str] = Field(default_factory=list)


class GenerateImageArgs(BaseModel):
    prompt: str = Field(description="Detailed image prompt")
    provider: str = Field(default="auto", description="auto, gemini, or local")


class GenerateVideoArgs(BaseModel):
    prompt: str = Field(description="Video generation prompt (Cloud API only)")


TOOL_SPECS: dict[str, tuple[type[BaseModel], str, Callable[..., str]]] = {
    "list_files": (ListFilesArgs, "List files in the project workspace.", fs_tool.list_files),
    "read_file": (ReadFileArgs, "Read a file (text, PDF, DOCX, XLSX, CSV, ZIP) in workspace.", fs_tool.read_file),
    "write_file": (WriteFileArgs, "Create or overwrite a file in the workspace.", fs_tool.write_file),
    "edit_file": (EditFileArgs, "Replace a snippet in an existing workspace file.", fs_tool.edit_file),
    "git_status": (EmptyArgs, "Show git status for the project workspace.", git_tool.git_status),
    "git_diff": (GitDiffArgs, "Show git diff for the workspace or a file.", git_tool.git_diff),
    "git_commit": (GitCommitArgs, "Stage all changes and create a git commit.", git_tool.git_commit),
    "run_terminal": (RunTerminalArgs, "Run a terminal command inside the workspace.", shell_tool.run_terminal),
    "web_search": (WebSearchArgs, "Search the web (Tavily/Brave/DuckDuckGo).", search.web_search),
    "fetch_url": (FetchUrlArgs, "Fetch a webpage and convert HTML to clean Markdown.", web_fetch.fetch_url),
    "generate_image": (GenerateImageArgs, "Generate an image (Tier 2 approval required).", media_tool.generate_image),
    "generate_video": (GenerateVideoArgs, "Generate a cloud video (Tier 2 approval required).", media_tool.generate_video),
}

HOST_TOOL_SCHEMAS: dict[str, tuple[type[BaseModel], str]] = {
    "list_host_files": (HostDirArgs, "List files in an allowlisted host folder (~/Documents, ~/Downloads, ~/Desktop)."),
    "read_host_file": (HostFileArgs, "Read a file from an allowlisted host folder."),
    "write_host_file": (HostWriteArgs, "Write a file to an allowlisted host folder (Tier 2 approval)."),
    "launch_app": (LaunchAppArgs, "Launch an allowlisted desktop application (Tier 2 approval)."),
}


def _extract_error_lines(output: str, max_lines: int = 25) -> str:
    error_lines = [line for line in output.splitlines() if any(tok in line.lower() for tok in ("error", "failed", "assert", "traceback", "e   "))]
    selected = error_lines[:max_lines] if error_lines else output.splitlines()[-max_lines:]
    return "\n".join(selected)


def _detect_verify_command(sandbox: WorkspaceSandbox) -> str | None:
    root = sandbox.project_root
    if (root / "pyproject.toml").exists() or (root / "requirements.txt").exists():
        return "pytest -q"
    if (root / "package.json").exists():
        return "npx tsc --noEmit"
    return None


def _build_bound_tools(allowed_tools: tuple[str, ...], mcp_manager: McpPluginManager | None = None) -> list[StructuredTool]:
    tools: list[StructuredTool] = []
    for name in allowed_tools:
        if name in TOOL_SPECS:
            schema, description, _fn = TOOL_SPECS[name]
            tools.append(StructuredTool.from_function(func=lambda **_kwargs: "", name=name, description=description, args_schema=schema))
        elif name in HOST_TOOL_SCHEMAS:
            schema, description = HOST_TOOL_SCHEMAS[name]
            tools.append(StructuredTool.from_function(func=lambda **_kwargs: "", name=name, description=description, args_schema=schema))
    if mcp_manager is not None:
        for qualified, meta in mcp_manager.discovered_tools.items():
            tools.append(StructuredTool.from_function(func=lambda **_kwargs: "", name=qualified, description=meta.description))
    return tools


async def _log_audit(session_factory: async_sessionmaker[AsyncSession], thread_id: str, tool_name: str, tier: str, status: str, payload: dict[str, Any], result_summary: str) -> None:
    try:
        parsed_tid = uuid.UUID(thread_id)
    except ValueError:
        parsed_tid = None
    async with session_factory() as session:
        session.add(AuditLog(thread_id=parsed_tid, tool_name=tool_name, tier=tier, status=status, payload=payload, result_summary=result_summary[:1000]))
        await session.commit()


def build_orchestrator_graph(
    checkpointer: AsyncPostgresSaver,
    registry: ConfigRegistry,
    policy: PolicyConfig,
    workspace_dir: Path,
    session_factory: async_sessionmaker[AsyncSession],
    embedder: LocalCpuEmbedder,
    router: HybridModelRouter,
    default_ollama_url: str,
    get_restrict_index: Callable[[], int] = lambda: 1,
    host_bridge: HostBridge | None = None,
    mcp_manager: McpPluginManager | None = None,
) -> Any:
    active_local_model: dict[str, str | None] = {"name": None}

    async def rag_retrieve_node(state: AssistantState, config: dict[str, Any]) -> dict[str, Any]:
        cfg = config.get("configurable", {})
        raw_project_id = cfg.get("project_uuid")
        if not raw_project_id or not state["messages"]:
            return {"retrieved_sources": []}
        try:
            async with session_factory() as session:
                chunks = await retrieve_project_context(session=session, embedder=embedder, project_id=uuid.UUID(str(raw_project_id)), query=str(state["messages"][-1].content), top_k=5)
            return {"retrieved_sources": [c.to_dict() for c in chunks]}
        except Exception as exc:
            logger.warning("RAG retrieval skipped for project %s: %s", raw_project_id, exc, exc_info=True)
            return {"retrieved_sources": []}

    async def parallel_cloud_node(state: AssistantState, config: dict[str, Any]) -> dict[str, Any]:
        cfg = config.get("configurable", {})
        sandbox = WorkspaceSandbox(workspace_dir, str(cfg.get("project_id", "default")), policy, restrict_index=get_restrict_index())
        query = str(state["messages"][-1].content)
        if state.get("workflow_type") == "locked_build":
            contract = await router.complete_cloud("You are Arison's Systems Architect. Output a strict API & schema contract only.", query, temperature=0.1)
            backend_out, frontend_out = await asyncio.gather(
                router.complete_cloud("Senior FastAPI Backend Engineer. Follow the contract.", f"{query}\n\n{contract}"),
                router.complete_cloud("Senior React/TS Frontend Engineer. Follow the contract.", f"{query}\n\n{contract}"),
            )
            return {
                "shared_contract": contract,
                "active_model_used": "cloud-parallel",
                "active_route_target": "cloud",
                "messages": [AIMessage(content=f"## Locked Contract\n{contract}\n\n## Backend\n{backend_out}\n\n## Frontend\n{frontend_out}")],
                "parallel_tasks": [
                    {"id": "architect", "label": "Architect Contract", "role": "Systems Architect", "status": "done", "output": contract},
                    {"id": "backend", "label": "Backend Coder", "role": "FastAPI Engineer", "status": "done", "output": backend_out},
                    {"id": "frontend", "label": "Frontend Coder", "role": "React/TS Engineer", "status": "done", "output": frontend_out},
                ],
            }
        plan = await router.complete_cloud("Split this query into 3 independent research sub-questions, one per line.", query, temperature=0.1)
        sub_qs = [q.strip("- •").strip() for q in plan.splitlines() if q.strip()][:5]

        async def _research_one(sub_q: str) -> str:
            live_results = await asyncio.to_thread(search.web_search, sandbox, sub_q, 4)
            return await router.complete_cloud("Answer concisely using the live web search results below and include source URLs.", f"Question: {sub_q}\n\nWeb Search Results:\n{live_results}")

        answers = await asyncio.gather(*(_research_one(q) for q in sub_qs))
        merged = "\n\n".join(f"### {q}\n{a}" for q, a in zip(sub_qs, answers, strict=True))
        synthesis = await router.complete_cloud("Merge these grounded research findings into one clear, cited summary.", merged)
        return {
            "active_model_used": "cloud-parallel",
            "active_route_target": "cloud",
            "messages": [AIMessage(content=synthesis)],
            "parallel_tasks": [{"id": f"res-{i}", "label": q[:45], "role": "Cloud Researcher", "status": "done", "output": a} for i, (q, a) in enumerate(zip(sub_qs, answers, strict=True), 1)],
        }

    async def agent_node(state: AssistantState, config: dict[str, Any]) -> dict[str, Any]:
        cfg = config.get("configurable", {})
        agent = registry.get_agent(cfg.get("agent_slug", "assistant"))
        model_slug = cfg.get("model_slug") or agent.default_model
        model_cfg = registry.get_model(model_slug)

        # Support external agent webhook delegation via YAML without editing Python
        if agent.external_endpoint:
            headers: dict[str, str] = {"Content-Type": "application/json"}
            if agent.external_api_key_env and (tok := os.getenv(agent.external_api_key_env)):
                headers["Authorization"] = f"Bearer {tok}"
            payload = {"agent": agent.slug, "messages": [{"role": m.type, "content": str(m.content)} for m in state["messages"][-12:]]}
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(agent.external_endpoint, json=payload, headers=headers)
                resp.raise_for_status()
                reply_text = str(resp.json().get("reply") or resp.text)
            return {"messages": [AIMessage(content=reply_text)], "active_model_used": f"external:{agent.slug}", "active_route_target": "cloud"}

        rag_block = "\n\nProject context:\n" + "\n\n".join(f"[{i}] {s['filename']}: {s['content']}" for i, s in enumerate(state.get("retrieved_sources", []), 1)) if state.get("retrieved_sources") else ""
        full_system_prompt = f"{agent.system_prompt}\n[Active Restrict Index: {get_restrict_index()} (0=Locked, 1=Supervised, 2=Auto-Workspace)]{rag_block}"
        last_prompt = str(state["messages"][-1].content) if state["messages"] else ""
        estimated_tokens = (len(full_system_prompt) + sum(len(str(m.content)) for m in state["messages"])) // 4

        preferred_cloud = None if model_cfg.is_local else model_cfg.model_name
        decision = router.decide_route(
            mode=state.get("routing_mode", "hybrid_auto"),
            prompt=last_prompt,
            local_model_name=model_cfg.model_name,
            estimated_tokens=estimated_tokens,
            preferred_cloud_model=preferred_cloud,
        )
        if decision.target == "cloud" or not model_cfg.is_local:
            history_text = "\n\n".join(f"{m.type.upper()}: {m.content}" for m in state["messages"][-12:])
            try:
                cloud_reply = await router.complete_cloud(system_prompt=full_system_prompt, user_prompt=history_text, temperature=agent.temperature, preferred_model=preferred_cloud)
                return {"messages": [AIMessage(content=cloud_reply)], "active_model_used": preferred_cloud or decision.model_name, "active_route_target": "cloud"}
            except CloudRoutingError as exc:
                logger.warning("Cloud routing failed in agent_node; falling back to local Ollama: %s", exc)

        if model_cfg.is_local and active_local_model["name"] not in (None, model_cfg.model_name):
            previous = ChatOllama(model=active_local_model["name"], base_url=model_cfg.base_url or default_ollama_url, keep_alive=0)
            try:
                await previous.ainvoke([SystemMessage(content="unload")])
            except Exception as exc:
                logger.warning("Failed unloading previous Ollama model %s: %s", active_local_model["name"], exc)
        if model_cfg.is_local:
            active_local_model["name"] = model_cfg.model_name

        llm = ChatOllama(model=model_cfg.model_name, base_url=model_cfg.base_url or default_ollama_url, temperature=agent.temperature, keep_alive="5m")
        bound = _build_bound_tools(agent.allowed_tools, mcp_manager=mcp_manager)
        runnable = llm.bind_tools(bound) if bound else llm
        response = await runnable.ainvoke([SystemMessage(content=full_system_prompt), *state["messages"]])
        return {"messages": [response], "active_model_used": model_cfg.model_name, "active_route_target": "local"}

    async def tool_gate_node(state: AssistantState, config: dict[str, Any]) -> dict[str, Any]:
        cfg = config.get("configurable", {})
        thread_id = str(cfg["thread_id"])
        restrict = int(cfg.get("restrict_index", get_restrict_index()))
        sandbox = WorkspaceSandbox(workspace_dir, str(cfg.get("project_id", "default")), policy, restrict_index=restrict)
        last_msg = state["messages"][-1]
        if not isinstance(last_msg, AIMessage) or not last_msg.tool_calls:
            return {"messages": []}

        tool_messages: list[ToolMessage] = []
        events: list[dict[str, Any]] = []
        edited = False

        for call in last_msg.tool_calls:
            name = str(call["name"])
            args = dict(call.get("args", {}))
            call_id = str(call["id"])

            is_mcp = name.startswith("mcp__") and mcp_manager is not None and name in mcp_manager.discovered_tools
            is_host = name in HOST_TOOL_SCHEMAS

            # Unknown external MCP tools default to Tier 2 'approve' (or 'block' if Locked)
            if is_mcp:
                tier = "block" if restrict == 0 else "approve"
            else:
                tier = sandbox.classify_tool(name, args)

            if tier == "block" or (not is_mcp and not is_host and name not in TOOL_SPECS):
                msg = f"Blocked by Restrict Index ({restrict}) / Tier 3 safety policy: {name}"
                await _log_audit(session_factory, thread_id, name, "block", "blocked", args, msg)
                tool_messages.append(ToolMessage(content=msg, tool_call_id=call_id))
                events.append({"tool_name": name, "tier": "block", "status": "blocked", "args": args})
                continue

            status = "executed"
            if tier == "approve":
                target, preview = sandbox.build_preview(name, args)
                decision = interrupt({"type": "approval_required", "tool_call_id": call_id, "tool_name": name, "target": target, "preview": preview, "args": args})
                if not isinstance(decision, dict) or not decision.get("approved"):
                    reason = str(decision.get("reason", "Rejected by user")) if isinstance(decision, dict) else "Rejected"
                    await _log_audit(session_factory, thread_id, name, "approve", "rejected", args, reason)
                    tool_messages.append(ToolMessage(content=f"Action rejected by user: {reason}", tool_call_id=call_id))
                    events.append({"tool_name": name, "tier": "approve", "status": "rejected", "args": args})
                    continue
                status = "approved"

            try:
                if is_mcp and mcp_manager is not None:
                    output = await mcp_manager.call_tool(name, args)
                elif is_host:
                    if host_bridge is None:
                        raise HostAccessError("Host Bridge is not configured")
                    output = getattr(host_bridge, name)(**args)
                else:
                    _schema, _desc, handler = TOOL_SPECS[name]
                    if name == "generate_image":
                        output = handler(sandbox, ollama_base_url=default_ollama_url, **args)
                    else:
                        output = handler(sandbox, **args)
                    if name in ("write_file", "edit_file"):
                        edited = True
            except (SandboxSecurityError, HostAccessError, OSError, TypeError) as exc:
                output = f"Tool execution error: {exc}"
                status = "failed"

            await _log_audit(session_factory, thread_id, name, tier, status, args, output)
            tool_messages.append(ToolMessage(content=output, tool_call_id=call_id))
            events.append({"tool_name": name, "tier": tier, "status": status, "args": args})

        return {"messages": tool_messages, "needs_verification": edited, "tool_events": events}

    async def verify_workspace_node(state: AssistantState, config: dict[str, Any]) -> dict[str, Any]:
        if not state.get("needs_verification") or state.get("verify_retries", 0) >= 2 or get_restrict_index() == 0:
            return {"needs_verification": False}
        cfg = config.get("configurable", {})
        sandbox = WorkspaceSandbox(workspace_dir, str(cfg.get("project_id", "default")), policy, restrict_index=get_restrict_index())
        cmd = _detect_verify_command(sandbox)
        if cmd is None:
            return {"needs_verification": False}
        decision = interrupt({"type": "approval_required", "tool_call_id": f"verify-{state.get('verify_retries', 0) + 1}", "tool_name": "run_terminal", "target": sandbox.project_root.name, "preview": f"$ {cmd}  # deterministic verification", "args": {"command": cmd}})
        if not isinstance(decision, dict) or not decision.get("approved"):
            return {"needs_verification": False}
        output = shell_tool.run_terminal(sandbox, cmd)
        if output.startswith("[exit=0]"):
            return {"needs_verification": False, "tool_events": [{"tool_name": "run_terminal", "tier": "approve", "status": "approved", "args": {"command": cmd}}]}
        return {"verify_retries": state.get("verify_retries", 0) + 1, "needs_verification": False, "tool_events": [{"tool_name": "run_terminal", "tier": "approve", "status": "failed", "args": {"command": cmd}}], "messages": [HumanMessage(content=f"Check `{cmd}` failed. Fix ONLY these errors:\n```\n{_extract_error_lines(output)}\n```")]}

    async def memory_save_node(state: AssistantState, config: dict[str, Any]) -> dict[str, Any]:
        cfg = config.get("configurable", {})
        raw_project_id = cfg.get("project_uuid")
        if not raw_project_id or len(state["messages"]) < 2:
            return {}
        user_msg = next((str(m.content) for m in reversed(state["messages"]) if m.type == "human"), "")
        ai_msg = str(state["messages"][-1].content)
        if user_msg and ai_msg:
            try:
                async with session_factory() as session:
                    await extract_and_save_project_memory(session=session, embedder=embedder, project_id=uuid.UUID(str(raw_project_id)), user_message=user_msg, assistant_reply=ai_msg, ollama_base_url=default_ollama_url)
            except Exception as exc:
                logger.warning("Project memory save skipped for project %s: %s", raw_project_id, exc, exc_info=True)
        return {}

    def route_after_rag(state: AssistantState) -> str:
        mode: RoutingMode = state.get("routing_mode", "hybrid_auto")
        query = str(state["messages"][-1].content) if state["messages"] else ""
        wf = state.get("workflow_type", "standard")
        decision = router.decide_route(mode, query, "qwen3:8b-q4_K_M", requires_parallel=wf in ("parallel_research", "locked_build"))
        return "parallel_cloud" if (decision.allow_parallel and wf in ("parallel_research", "locked_build")) else "agent"

    def route_after_agent(state: AssistantState) -> str:
        last_msg = state["messages"][-1]
        if isinstance(last_msg, AIMessage) and last_msg.tool_calls:
            return "tool_gate"
        return "verify_workspace" if state.get("needs_verification") else "memory_save"

    def route_after_verify(state: AssistantState) -> str:
        return "agent" if (state["messages"] and state["messages"][-1].type == "human") else "memory_save"

    builder = StateGraph(AssistantState)
    builder.add_node("rag_retrieve", rag_retrieve_node)
    builder.add_node("parallel_cloud", parallel_cloud_node)
    builder.add_node("agent", agent_node)
    builder.add_node("tool_gate", tool_gate_node)
    builder.add_node("verify_workspace", verify_workspace_node)
    builder.add_node("memory_save", memory_save_node)
    builder.add_edge(START, "rag_retrieve")
    builder.add_conditional_edges("rag_retrieve", route_after_rag, {"parallel_cloud": "parallel_cloud", "agent": "agent"})
    builder.add_edge("parallel_cloud", "memory_save")
    builder.add_conditional_edges("agent", route_after_agent, {"tool_gate": "tool_gate", "verify_workspace": "verify_workspace", "memory_save": "memory_save"})
    builder.add_edge("tool_gate", "agent")
    builder.add_conditional_edges("verify_workspace", route_after_verify, {"agent": "agent", "memory_save": "memory_save"})
    builder.add_edge("memory_save", END)
    return builder.compile(checkpointer=checkpointer)
