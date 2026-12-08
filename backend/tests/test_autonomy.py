from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.core.loader import ConfigRegistry
from app.llm.cloud_router import HybridModelRouter
from app.orchestrator.autonomous import AutonomousGoalRunner
from app.orchestrator.reflection import ReflectionEngine
from app.tools.sandbox import PolicyConfig, PolicyTiers, WorkspaceSandbox


class _FakeScalars:
    def all(self) -> list[Any]:
        return []


class _FakeSession:
    def __init__(self) -> None:
        self.added: list[Any] = []

    async def scalars(self, _stmt: Any) -> _FakeScalars:
        return _FakeScalars()

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def commit(self) -> None:
        return None


def _build_policy() -> PolicyConfig:
    return PolicyConfig(
        default_profile="standard",
        profiles={
            "locked": PolicyTiers(auto=("read_file", "list_files"), approve=(), block=("write_file", "edit_file", "git_commit", "run_terminal")),
            "standard": PolicyTiers(auto=("read_file", "list_files"), approve=("write_file", "edit_file", "git_commit", "run_terminal"), block=("delete_system_file",)),
            "workspace_auto": PolicyTiers(auto=("read_file", "list_files", "write_file", "edit_file"), approve=("git_commit", "run_terminal"), block=("delete_system_file",)),
        },
        blocked_path_patterns=(".env", "*.key"),
        blocked_command_patterns=("rm -rf",),
    )


def test_restrict_index_levels_enforce_tool_policy(tmp_path: Path) -> None:
    policy = _build_policy()
    locked = WorkspaceSandbox(tmp_path, "proj", policy, restrict_index=0)
    assert locked.classify_tool("read_file", {"path": "a.py"}) == "auto"
    assert locked.classify_tool("write_file", {"path": "a.py"}) == "block"
    assert locked.classify_tool("run_terminal", {"command": "pytest -q"}) == "block"

    supervised = WorkspaceSandbox(tmp_path, "proj", policy, restrict_index=1)
    assert supervised.classify_tool("write_file", {"path": "a.py"}) == "approve"

    auto_ws = WorkspaceSandbox(tmp_path, "proj", policy, restrict_index=2)
    assert auto_ws.classify_tool("write_file", {"path": "a.py"}) == "auto"
    assert auto_ws.classify_tool("git_commit", {"message": "x"}) == "approve"
    assert auto_ws.classify_tool("write_file", {"path": "../escape.py"}) == "block"


def test_restrict_index_zero_blocks_goals_and_emergency_stop_cancels_tasks() -> None:
    state = {"restrict": 0}
    events: list[dict[str, Any]] = []

    async def _broadcast(_tid: str, payload: dict[str, Any]) -> None:
        events.append(payload)

    class _SlowGraph:
        async def astream(self, *_args: Any, **_kwargs: Any) -> Any:
            await asyncio.sleep(5)
            yield ("updates", {})

    runner = AutonomousGoalRunner(_SlowGraph(), HybridModelRouter(), "http://localhost:11434", lambda: state["restrict"], _broadcast)

    async def _run() -> None:
        with pytest.raises(PermissionError):
            await runner.start_goal(project_id="default", project_uuid="u", ui_thread_id="t", agent_slug="coder", routing_mode="local_only", goal="Write tests")

        state["restrict"] = 2
        async def _fake_decompose(_g: str, _m: str) -> list[str]:
            return ["Step 1", "Step 2", "Step 3"]
        runner._decompose_goal = _fake_decompose  # type: ignore[method-assign]

        run = await runner.start_goal(project_id="default", project_uuid="u", ui_thread_id="t", agent_slug="coder", routing_mode="local_only", goal="Write tests")
        await asyncio.sleep(0.05)
        cancelled = await runner.emergency_stop_all()
        assert cancelled == 1
        assert run.status == "stopped"

    asyncio.run(_run())


def test_reflection_never_writes_yaml_without_approval(tmp_path: Path, monkeypatch: Any) -> None:
    (tmp_path / "agents").mkdir()
    (tmp_path / "models").mkdir()
    agent_file = tmp_path / "agents" / "coder.yaml"
    original_yaml = "slug: coder\nname: Coder\nrole: Engineer\ndefault_model: qwen3-4b\ntemperature: 0.2\nallowed_tools:\n- read_file\nsystem_prompt: Original.\n"
    agent_file.write_text(original_yaml, encoding="utf-8")
    (tmp_path / "models" / "qwen3-4b.yaml").write_text("slug: qwen3-4b\nprovider: ollama\nmodel_name: qwen3:4b\nis_local: true\n", encoding="utf-8")

    registry = ConfigRegistry(tmp_path)
    engine = ReflectionEngine(registry, HybridModelRouter(), "http://localhost:11434")

    async def _fake_candidate(_cur: str, _logs: str, _mode: str) -> dict[str, Any]:
        return {"slug": "coder", "name": "Coder", "role": "Engineer", "default_model": "qwen3-4b", "temperature": 0.2, "allowed_tools": ["read_file", "edit_file"], "system_prompt": "Upgraded prompt."}

    monkeypatch.setattr(engine, "_generate_candidate_dict", _fake_candidate)
    fake_session = _FakeSession()

    async def _run() -> None:
        proposal = await engine.propose_improvement(fake_session, "coder", "local_only")  # type: ignore[arg-type]
        assert agent_file.read_text(encoding="utf-8") == original_yaml
        assert proposal.to_card_payload()["tool_name"] == "update_agent_config"

        rej = await engine.apply_improvement(fake_session, "coder", proposal.proposal_id, approved=False)  # type: ignore[arg-type]
        assert rej["status"] == "rejected"
        assert agent_file.read_text(encoding="utf-8") == original_yaml

        proposal2 = await engine.propose_improvement(fake_session, "coder", "local_only")  # type: ignore[arg-type]
        app_res = await engine.apply_improvement(fake_session, "coder", proposal2.proposal_id, approved=True)  # type: ignore[arg-type]
        assert app_res["status"] == "approved"
        assert app_res["reloaded"] is True
        assert "Upgraded prompt." in agent_file.read_text(encoding="utf-8")

    asyncio.run(_run())
