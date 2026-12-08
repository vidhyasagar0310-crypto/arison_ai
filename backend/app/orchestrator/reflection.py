from __future__ import annotations

import difflib
import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.loader import AgentConfig, ConfigRegistry
from app.db.models import AuditLog
from app.llm.cloud_router import CloudRoutingError, HybridModelRouter, RoutingMode

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ImprovementProposal:
    proposal_id: str
    agent_slug: str
    target_path: Path
    display_target: str
    rationale: str
    proposed_yaml: str
    unified_diff: str

    def to_card_payload(self) -> dict[str, Any]:
        return {
            "type": "approval_required",
            "tool_call_id": self.proposal_id,
            "proposal_id": self.proposal_id,
            "tool_name": "update_agent_config",
            "target": self.display_target,
            "preview": self.unified_diff,
            "rationale": self.rationale,
            "args": {"agent_slug": self.agent_slug, "target": self.display_target},
        }


class ReflectionEngine:
    """Queries failed/rejected/blocked audit_logs and proposes approval-gated YAML upgrades."""

    def __init__(self, registry: ConfigRegistry, router: HybridModelRouter, ollama_base_url: str) -> None:
        self._registry = registry
        self._router = router
        self._ollama_base_url = ollama_base_url
        self._pending: dict[str, ImprovementProposal] = {}

    async def propose_improvement(self, session: AsyncSession, agent_slug: str, routing_mode: RoutingMode = "hybrid_auto") -> ImprovementProposal:
        agent = self._registry.get_agent(agent_slug)
        target_path = Path(agent.source_file).resolve()
        current_yaml = target_path.read_text(encoding="utf-8")

        stmt = (
            select(AuditLog)
            .where(AuditLog.status.in_(("failed", "rejected", "blocked")))
            .order_by(AuditLog.created_at.desc())
            .limit(20)
        )
        logs = (await session.scalars(stmt)).all()
        log_lines = [f"- [{log.tier}/{log.status}] {log.tool_name}: {str(log.result_summary or '')[:140]}" for log in logs]
        logs_summary = "\n".join(log_lines) if log_lines else "(no recent failed/rejected/blocked logs; refine clarity & safety)"

        proposed_data = await self._generate_candidate_dict(current_yaml, logs_summary, routing_mode)
        validated = AgentConfig.model_validate({**proposed_data, "source_file": str(target_path)})
        clean_dict = {
            "slug": validated.slug,
            "name": validated.name,
            "role": validated.role,
            "default_model": validated.default_model,
            "temperature": validated.temperature,
            "allowed_tools": list(validated.allowed_tools),
            "system_prompt": validated.system_prompt,
        }
        proposed_yaml = yaml.safe_dump(clean_dict, sort_keys=False, allow_unicode=True)
        diff = "".join(difflib.unified_diff(current_yaml.splitlines(keepends=True), proposed_yaml.splitlines(keepends=True), fromfile=f"a/configs/agents/{agent_slug}.yaml", tofile=f"b/configs/agents/{agent_slug}.yaml"))
        if not diff.strip():
            clean_dict["system_prompt"] = validated.system_prompt.rstrip() + "\nAlways verify assumptions against workspace files before proposing edits.\n"
            proposed_yaml = yaml.safe_dump(clean_dict, sort_keys=False, allow_unicode=True)
            diff = "".join(difflib.unified_diff(current_yaml.splitlines(keepends=True), proposed_yaml.splitlines(keepends=True), fromfile=f"a/configs/agents/{agent_slug}.yaml", tofile=f"b/configs/agents/{agent_slug}.yaml"))

        proposal = ImprovementProposal(
            proposal_id=str(uuid.uuid4()),
            agent_slug=agent_slug,
            target_path=target_path,
            display_target=f"configs/agents/{agent_slug}.yaml",
            rationale=f"Analyzed {len(logs)} failed/rejected/blocked audit events to refine {agent_slug}.",
            proposed_yaml=proposed_yaml,
            unified_diff=diff,
        )
        # NEVER write to disk here — only store pending proposal
        self._pending[proposal.proposal_id] = proposal
        return proposal

    async def _generate_candidate_dict(self, current_yaml: str, logs_summary: str, routing_mode: RoutingMode) -> dict[str, Any]:
        sys_prompt = "You are Arison's Prompt & Policy Optimizer. Given an agent YAML config and recent failed/rejected/blocked audit logs, propose ONE concrete improvement. Output ONLY valid raw YAML matching the original keys."
        user_prompt = f"Current YAML:\n{current_yaml}\n\nRecent Audit Logs:\n{logs_summary}"
        raw = ""
        decision = self._router.decide_route(routing_mode, user_prompt, "qwen3:4b")
        if decision.target == "cloud":
            try:
                raw = await self._router.complete_cloud(sys_prompt, user_prompt, temperature=0.15)
            except CloudRoutingError as exc:
                logger.warning("Cloud reflection failed; falling back to local Ollama: %s", exc)
        if not raw:
            try:
                llm = ChatOllama(model="qwen3:4b", base_url=self._ollama_base_url, temperature=0.15, keep_alive="5m")
                resp = await llm.ainvoke([SystemMessage(content=sys_prompt), HumanMessage(content=user_prompt)])
                raw = str(resp.content)
            except Exception as exc:
                logger.warning("Local reflection LLM unavailable; using deterministic fallback: %s", exc)
        cleaned = raw.strip().removeprefix("```yaml").removeprefix("```").removesuffix("```").strip()
        try:
            parsed = yaml.safe_load(cleaned)
            if isinstance(parsed, dict) and "slug" in parsed and "system_prompt" in parsed:
                return parsed
        except yaml.YAMLError:
            pass
        base = yaml.safe_load(current_yaml)
        assert isinstance(base, dict)
        return base

    async def apply_improvement(self, session: AsyncSession, agent_slug: str, proposal_id: str, approved: bool, reason: str = "") -> dict[str, Any]:
        proposal = self._pending.pop(proposal_id, None)
        if proposal is None or proposal.agent_slug != agent_slug:
            raise KeyError(f"Unknown or expired proposal '{proposal_id}' for agent '{agent_slug}'")

        if not approved:
            session.add(AuditLog(thread_id=None, tool_name="update_agent_config", tier="approve", status="rejected", payload={"agent_slug": agent_slug, "target": proposal.display_target}, result_summary=reason or "Rejected by user"))
            await session.commit()
            return {"status": "rejected", "reloaded": False, "target": proposal.display_target}

        parsed = yaml.safe_load(proposal.proposed_yaml)
        AgentConfig.model_validate({**parsed, "source_file": str(proposal.target_path)})
        proposal.target_path.write_text(proposal.proposed_yaml, encoding="utf-8")
        self._registry.reload()

        session.add(AuditLog(thread_id=None, tool_name="update_agent_config", tier="approve", status="approved", payload={"agent_slug": agent_slug, "target": proposal.display_target}, result_summary="Applied approved agent YAML upgrade and reloaded ConfigRegistry"))
        await session.commit()
        return {"status": "approved", "reloaded": True, "target": proposal.display_target}
