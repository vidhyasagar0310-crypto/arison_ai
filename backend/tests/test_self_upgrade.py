from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from typing import Any

import pytest

from app.llm.cloud_router import HybridModelRouter
from app.orchestrator.self_upgrade import (
    PROTECTED_SELF_PATHS,
    SelfUpgradeEngine,
    SelfUpgradeError,
    SelfUpgradeSecurityError,
    SelfUpgradeVerificationError,
    assert_paths_allowed,
)


class _FakeSession:
    def __init__(self) -> None:
        self.added: list[Any] = []

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def commit(self) -> None:
        return None


def _init_temp_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "backend" / "app").mkdir(parents=True)
    (repo / "backend" / "app" / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@arison.os"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Arison Test"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


@pytest.mark.parametrize("protected", sorted(PROTECTED_SELF_PATHS))
def test_protected_security_core_paths_are_strictly_blocked(protected: str) -> None:
    with pytest.raises(SelfUpgradeSecurityError, match="Immutable Security Core"):
        assert_paths_allowed([protected])


def test_restrict_index_zero_and_local_only_block_self_upgrade(tmp_path: Path) -> None:
    _init_temp_git_repo(tmp_path / "repo")
    state = {"restrict": 0}
    engine = SelfUpgradeEngine(tmp_path / "repo", HybridModelRouter(), lambda: state["restrict"])

    async def _run() -> None:
        with pytest.raises(SelfUpgradeSecurityError, match="Restrict Index is 0"):
            await engine.propose_upgrade("Add helper function", routing_mode="hybrid_auto")

        state["restrict"] = 1
        with pytest.raises(SelfUpgradeError, match="Cloud API"):
            await engine.propose_upgrade("Add helper function", routing_mode="local_only")

    asyncio.run(_run())


def test_failed_verification_aborts_and_cleans_up_worktree(tmp_path: Path, monkeypatch: Any) -> None:
    repo = tmp_path / "repo"
    _init_temp_git_repo(repo)
    engine = SelfUpgradeEngine(repo, HybridModelRouter(), lambda: 1)

    async def _fake_patch(_goal: str, feedback: str = "") -> dict[str, Any]:
        return {"summary": "Broken patch", "changes": [{"path": "backend/app/helper.py", "content": "VALUE = 2\n"}]}

    monkeypatch.setattr(engine, "_request_patch_json", _fake_patch)
    monkeypatch.setattr(engine, "_verify_worktree", lambda _wt, _files: (False, "", "pytest failed: AssertionError"))

    async def _run() -> None:
        with pytest.raises(SelfUpgradeVerificationError, match="Verification failed"):
            await engine.propose_upgrade("Change helper value", routing_mode="hybrid_auto")
        # main must remain untouched
        assert (repo / "backend" / "app" / "helper.py").read_text(encoding="utf-8") == "VALUE = 1\n"

    asyncio.run(_run())


def test_rejected_proposal_cleans_up_without_modifying_main(tmp_path: Path, monkeypatch: Any) -> None:
    repo = tmp_path / "repo"
    _init_temp_git_repo(repo)
    engine = SelfUpgradeEngine(repo, HybridModelRouter(), lambda: 1)

    async def _fake_patch(_goal: str, feedback: str = "") -> dict[str, Any]:
        return {"summary": "Update helper", "changes": [{"path": "backend/app/helper.py", "content": "VALUE = 42\n"}]}

    monkeypatch.setattr(engine, "_request_patch_json", _fake_patch)
    monkeypatch.setattr(engine, "_verify_worktree", lambda _wt, _files: (True, "pytest: PASS · ruff: PASS", ""))

    async def _run() -> None:
        proposal = await engine.propose_upgrade("Set VALUE to 42", routing_mode="hybrid_auto")
        assert proposal.to_card_payload()["tool_name"] == "self_upgrade_code"
        assert (repo / "backend" / "app" / "helper.py").read_text(encoding="utf-8") == "VALUE = 1\n"

        res = await engine.apply_decision(_FakeSession(), proposal.proposal_id, approved=False, reason="Skip")  # type: ignore[arg-type]
        assert res["status"] == "rejected"
        assert res["restart_required"] is False
        assert (repo / "backend" / "app" / "helper.py").read_text(encoding="utf-8") == "VALUE = 1\n"
        assert not proposal.worktree_dir.exists()

    asyncio.run(_run())
