from __future__ import annotations

import json
import logging
import subprocess
import tempfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog
from app.llm.cloud_router import CloudRoutingError, HybridModelRouter, RoutingMode

logger = logging.getLogger(__name__)

# Immutable Security Core — can NEVER be modified by any automated self-upgrade
PROTECTED_SELF_PATHS: frozenset[str] = frozenset(
    {
        "backend/app/tools/sandbox.py",
        "backend/app/tools/host_bridge.py",
        "backend/app/tools/shell_tool.py",
        "backend/main.py",
        "configs/policies.yaml",
        "configs/host_access.yaml",
    }
)


class SelfUpgradeError(RuntimeError):
    """Base error for code self-upgrade failures."""


class SelfUpgradeSecurityError(PermissionError):
    """Raised when a self-upgrade violates protected paths or Restrict Index == 0."""


class SelfUpgradeVerificationError(SelfUpgradeError):
    """Raised when mandatory pytest / ruff / tsc verification fails inside the worktree."""


@dataclass(frozen=True)
class SelfUpgradeProposal:
    proposal_id: str
    branch_name: str
    worktree_dir: Path
    goal: str
    summary: str
    changed_files: tuple[str, ...]
    git_diff: str
    verification_summary: str

    def to_card_payload(self) -> dict[str, Any]:
        return {
            "type": "approval_required",
            "tool_call_id": self.proposal_id,
            "proposal_id": self.proposal_id,
            "tool_name": "self_upgrade_code",
            "target": f"branch: {self.branch_name}",
            "preview": self.git_diff,
            "rationale": self.summary,
            "verification_summary": self.verification_summary,
            "args": {
                "branch": self.branch_name,
                "changed_files": list(self.changed_files),
            },
        }


def normalize_repo_path(raw_path: str) -> str:
    cleaned = raw_path.strip().replace("\\", "/").lstrip("./")
    if not cleaned or cleaned.startswith("/") or ".." in Path(cleaned).parts:
        raise SelfUpgradeSecurityError(f"Invalid or escaping repo path blocked: '{raw_path}'")
    return cleaned


def assert_paths_allowed(paths: list[str]) -> list[str]:
    normalized: list[str] = []
    for raw in paths:
        norm = normalize_repo_path(raw)
        if norm in PROTECTED_SELF_PATHS:
            raise SelfUpgradeSecurityError(
                f"Immutable Security Core path cannot be modified by self-upgrade: '{norm}'"
            )
        normalized.append(norm)
    return normalized


class SelfUpgradeEngine:
    """Isolated Git worktree + Cloud-only codegen + mandatory test verification."""

    def __init__(
        self,
        repo_root: Path,
        router: HybridModelRouter,
        get_restrict_index: Callable[[], int],
    ) -> None:
        self._repo_root = repo_root.resolve()
        self._router = router
        self._get_restrict_index = get_restrict_index
        self._pending: dict[str, SelfUpgradeProposal] = {}

    def _run_cmd(self, args: list[str], cwd: Path, timeout: int = 90) -> tuple[int, str]:
        result = subprocess.run(
            args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=False,
            check=False,
        )
        return result.returncode, f"{result.stdout}{result.stderr}".strip()

    def _cleanup_worktree(self, worktree_dir: Path, branch_name: str) -> None:
        self._run_cmd(["git", "worktree", "remove", "--force", str(worktree_dir)], cwd=self._repo_root)
        self._run_cmd(["git", "branch", "-D", branch_name], cwd=self._repo_root)
        if worktree_dir.exists():
            subprocess.run(["rm", "-rf", str(worktree_dir)], check=False)

    async def _request_patch_json(self, goal: str, feedback: str = "") -> dict[str, Any]:
        sys_prompt = (
            "You are Arison's Self-Upgrade Code Engineer. Propose a minimal, clean code upgrade. "
            "NEVER touch protected security files: " + ", ".join(sorted(PROTECTED_SELF_PATHS)) + ". "
            'Return ONLY valid JSON: {"summary": "...", "changes": [{"path": "relative/path.py", "content": "full file text"}]}'
        )
        user_prompt = f"Upgrade goal:\n{goal}"
        if feedback:
            user_prompt += f"\n\nPrevious verification failed. Fix these exact errors:\n{feedback[:2500]}"
        try:
            raw = await self._router.complete_cloud(sys_prompt, user_prompt, temperature=0.1)
        except CloudRoutingError as exc:
            raise SelfUpgradeError(f"Cloud codegen unavailable: {exc}") from exc

        cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise SelfUpgradeError(f"Cloud model returned invalid JSON patch: {exc}") from exc
        if not isinstance(parsed, dict) or not isinstance(parsed.get("changes"), list) or not parsed["changes"]:
            raise SelfUpgradeError("Patch JSON must contain a non-empty 'changes' list")
        return parsed

    def _apply_changes_to_worktree(self, worktree_dir: Path, changes: list[dict[str, Any]]) -> list[str]:
        raw_paths = [str(c.get("path", "")) for c in changes]
        safe_paths = assert_paths_allowed(raw_paths)
        for norm_path, change in zip(safe_paths, changes, strict=True):
            target = (worktree_dir / norm_path).resolve()
            if not target.is_relative_to(worktree_dir.resolve()):
                raise SelfUpgradeSecurityError(f"Target escapes worktree: '{norm_path}'")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(str(change.get("content", "")), encoding="utf-8")
        return safe_paths

    def _verify_worktree(self, worktree_dir: Path, changed_files: list[str]) -> tuple[bool, str, str]:
        checks: list[str] = []
        failures: list[str] = []

        backend_dir = worktree_dir / "backend"
        if backend_dir.exists():
            rc_pytest, out_pytest = self._run_cmd(["pytest", "-q"], cwd=backend_dir)
            if rc_pytest == 0:
                checks.append("pytest: PASS")
            else:
                failures.append(f"pytest failed (exit={rc_pytest}):\n{out_pytest[-1500:]}")

            rc_ruff, out_ruff = self._run_cmd(["ruff", "check", "."], cwd=backend_dir)
            if rc_ruff == 0:
                checks.append("ruff: PASS")
            else:
                failures.append(f"ruff failed (exit={rc_ruff}):\n{out_ruff[-1000:]}")

        if any(p.startswith("frontend/") for p in changed_files):
            frontend_dir = worktree_dir / "frontend"
            if frontend_dir.exists():
                rc_tsc, out_tsc = self._run_cmd(["npx", "tsc", "--noEmit"], cwd=frontend_dir)
                if rc_tsc == 0:
                    checks.append("tsc: PASS")
                else:
                    failures.append(f"tsc failed (exit={rc_tsc}):\n{out_tsc[-1500:]}")

        if failures:
            return False, " · ".join(checks), "\n\n".join(failures)
        return True, " · ".join(checks) or "verified", ""

    async def propose_upgrade(self, goal: str, routing_mode: RoutingMode = "hybrid_auto") -> SelfUpgradeProposal:
        if self._get_restrict_index() == 0:
            raise SelfUpgradeSecurityError("Self-upgrade blocked: Restrict Index is 0 (Locked).")
        if routing_mode == "local_only":
            raise SelfUpgradeError("Code self-upgrade requires Cloud API (Claude/Gemini). Switch out of Local Only mode.")

        short_id = uuid.uuid4().hex[:8]
        branch_name = f"self-upgrade/{short_id}"
        worktree_dir = Path(tempfile.mkdtemp(prefix=f"arison_upgrade_{short_id}_")).resolve()

        rc, out = self._run_cmd(["git", "worktree", "add", "-b", branch_name, str(worktree_dir)], cwd=self._repo_root)
        if rc != 0:
            self._cleanup_worktree(worktree_dir, branch_name)
            raise SelfUpgradeError(f"Failed creating isolated git worktree: {out}")

        try:
            feedback = ""
            summary = ""
            changed_files: list[str] = []
            verification_summary = ""

            # Up to 2 attempts total (initial + at most 1 auto-fix retry)
            for attempt in range(2):
                patch = await self._request_patch_json(goal, feedback=feedback)
                summary = str(patch.get("summary", goal))
                changed_files = self._apply_changes_to_worktree(worktree_dir, patch["changes"])
                ok, verification_summary, error_log = self._verify_worktree(worktree_dir, changed_files)
                if ok:
                    break
                feedback = error_log
                if attempt == 1:
                    raise SelfUpgradeVerificationError(f"Verification failed after auto-fix retry:\n{error_log}")

            self._run_cmd(["git", "add", *changed_files], cwd=worktree_dir)
            rc_commit, out_commit = self._run_cmd(["git", "commit", "-m", f"self-upgrade: {summary[:72]}"], cwd=worktree_dir)
            if rc_commit != 0:
                raise SelfUpgradeError(f"Failed committing isolated upgrade branch: {out_commit}")

            _rc_diff, diff_text = self._run_cmd(["git", "diff", "HEAD~1..HEAD"], cwd=worktree_dir)
            proposal = SelfUpgradeProposal(
                proposal_id=short_id,
                branch_name=branch_name,
                worktree_dir=worktree_dir,
                goal=goal,
                summary=summary,
                changed_files=tuple(changed_files),
                git_diff=diff_text or "(empty diff)",
                verification_summary=verification_summary,
            )
            self._pending[proposal.proposal_id] = proposal
            return proposal
        except Exception:
            self._cleanup_worktree(worktree_dir, branch_name)
            raise

    async def apply_decision(
        self,
        session: AsyncSession,
        proposal_id: str,
        approved: bool,
        reason: str = "",
    ) -> dict[str, Any]:
        proposal = self._pending.pop(proposal_id, None)
        if proposal is None:
            raise KeyError(f"Unknown or expired self-upgrade proposal: '{proposal_id}'")

        if not approved:
            self._cleanup_worktree(proposal.worktree_dir, proposal.branch_name)
            session.add(
                AuditLog(
                    thread_id=None,
                    tool_name="self_upgrade_code",
                    tier="approve",
                    status="rejected",
                    payload={"branch": proposal.branch_name, "changed_files": list(proposal.changed_files)},
                    result_summary=reason or "Rejected by user; isolated worktree deleted",
                )
            )
            await session.commit()
            return {"status": "rejected", "branch": proposal.branch_name, "restart_required": False}

        # Re-assert protected paths before merging into main
        assert_paths_allowed(list(proposal.changed_files))

        rc_merge, out_merge = self._run_cmd(["git", "merge", "--ff-only", proposal.branch_name], cwd=self._repo_root)
        if rc_merge != 0:
            rc_merge, out_merge = self._run_cmd(["git", "merge", "--no-ff", "-m", f"Merge {proposal.branch_name}", proposal.branch_name], cwd=self._repo_root)
        self._cleanup_worktree(proposal.worktree_dir, proposal.branch_name)

        if rc_merge != 0:
            session.add(
                AuditLog(
                    thread_id=None,
                    tool_name="self_upgrade_code",
                    tier="approve",
                    status="failed",
                    payload={"branch": proposal.branch_name},
                    result_summary=f"Merge failed: {out_merge[:400]}",
                )
            )
            await session.commit()
            raise SelfUpgradeError(f"Failed merging verified branch into main: {out_merge}")

        session.add(
            AuditLog(
                thread_id=None,
                tool_name="self_upgrade_code",
                tier="approve",
                status="approved",
                payload={"branch": proposal.branch_name, "changed_files": list(proposal.changed_files)},
                result_summary=f"Merged verified code upgrade ({proposal.verification_summary}); restart required",
            )
        )
        await session.commit()
        return {
            "status": "approved",
            "branch": proposal.branch_name,
            "changed_files": list(proposal.changed_files),
            "restart_required": True,
        }
