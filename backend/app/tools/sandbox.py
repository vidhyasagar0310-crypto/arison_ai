from __future__ import annotations

import difflib
import fnmatch
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

PolicyTier = Literal["auto", "approve", "block"]
RestrictLevel = Literal[0, 1, 2]

RESTRICT_PROFILE_MAP: dict[int, str] = {
    0: "locked",
    1: "standard",
    2: "workspace_auto",
}


class SandboxSecurityError(PermissionError):
    """Raised when a tool escapes the workspace or violates Tier 3 policy."""


class PolicyTiers(BaseModel):
    model_config = ConfigDict(frozen=True)
    auto: tuple[str, ...] = ()
    approve: tuple[str, ...] = ()
    block: tuple[str, ...] = ()


class PolicyConfig(BaseModel):
    model_config = ConfigDict(frozen=True)
    default_profile: str = "standard"
    profiles: dict[str, PolicyTiers] = Field(default_factory=dict)
    tiers: PolicyTiers | None = None
    blocked_path_patterns: tuple[str, ...] = ()
    blocked_command_patterns: tuple[str, ...] = ()

    def resolve_tiers(self, restrict_index: int | None = None, profile: str | None = None) -> PolicyTiers:
        selected = profile
        if selected is None and restrict_index is not None:
            selected = RESTRICT_PROFILE_MAP.get(restrict_index, self.default_profile)
        if self.profiles:
            key = selected or self.default_profile
            if key in self.profiles:
                return self.profiles[key]
            if self.default_profile in self.profiles:
                return self.profiles[self.default_profile]
        return self.tiers or PolicyTiers()


def load_policy_config(policy_path: Path) -> PolicyConfig:
    if not policy_path.exists():
        raise FileNotFoundError(f"Policy file not found: {policy_path}")
    data = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid policy mapping in {policy_path}")
    return PolicyConfig.model_validate(data)


class WorkspaceSandbox:
    _SAFE_PROJECT_ID = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

    def __init__(
        self,
        base_workspace: Path,
        project_id: str,
        policy: PolicyConfig,
        restrict_index: int = 1,
    ) -> None:
        if not self._SAFE_PROJECT_ID.match(project_id):
            raise SandboxSecurityError(f"Invalid project_id: '{project_id}'")
        self._base = base_workspace.resolve()
        self._project_root = (self._base / project_id).resolve()
        if not self._project_root.is_relative_to(self._base):
            raise SandboxSecurityError("Project root escapes base workspace")
        self._project_root.mkdir(parents=True, exist_ok=True)
        self._policy = policy
        self._restrict_index = restrict_index
        self._tiers = policy.resolve_tiers(restrict_index=restrict_index)

    @property
    def project_root(self) -> Path:
        return self._project_root

    def resolve_path(self, relative_path: str) -> Path:
        raw = Path(relative_path)
        if raw.is_absolute():
            raise SandboxSecurityError(f"Absolute paths are forbidden: '{relative_path}'")
        candidate = (self._project_root / raw).resolve()
        if not candidate.is_relative_to(self._project_root):
            raise SandboxSecurityError(f"Path traversal outside workspace blocked: '{relative_path}'")
        rel_str = candidate.relative_to(self._project_root).as_posix()
        for pattern in self._policy.blocked_path_patterns:
            if fnmatch.fnmatch(candidate.name, pattern) or fnmatch.fnmatch(rel_str, pattern):
                raise SandboxSecurityError(f"Access to sensitive file blocked by policy: '{rel_str}'")
        return candidate

    def is_command_blocked(self, command: str) -> bool:
        normalized = " ".join(command.lower().split())
        if any(p.lower() in normalized for p in self._policy.blocked_command_patterns):
            return True
        for path_pat in self._policy.blocked_path_patterns:
            token = path_pat.replace("*", "")
            if token and token.lower() in normalized:
                return True
        return False

    def classify_tool(self, tool_name: str, args: dict[str, Any]) -> PolicyTier:
        if tool_name in self._tiers.block:
            return "block"
        if tool_name == "run_terminal":
            cmd = str(args.get("command", ""))
            if not cmd.strip() or self.is_command_blocked(cmd):
                return "block"
        if args.get("path"):
            try:
                self.resolve_path(str(args["path"]))
            except SandboxSecurityError:
                return "block"
        if tool_name in self._tiers.auto:
            return "auto"
        if tool_name in self._tiers.approve:
            return "approve"
        return "block"

    def build_preview(self, tool_name: str, args: dict[str, Any]) -> tuple[str, str]:
        if tool_name == "write_file":
            rel_path = str(args.get("path", ""))
            new_content = str(args.get("content", ""))
            target_path = self.resolve_path(rel_path)
            old_lines = target_path.read_text(encoding="utf-8").splitlines(keepends=True) if target_path.exists() else []
            diff = "".join(difflib.unified_diff(old_lines, new_content.splitlines(keepends=True), fromfile=f"a/{rel_path}", tofile=f"b/{rel_path}"))
            return rel_path, diff or "(no content changes)"
        if tool_name == "edit_file":
            rel_path = str(args.get("path", ""))
            target_path = self.resolve_path(rel_path)
            current = target_path.read_text(encoding="utf-8") if target_path.exists() else ""
            updated = current.replace(str(args.get("old_text", "")), str(args.get("new_text", "")), 1)
            diff = "".join(difflib.unified_diff(current.splitlines(keepends=True), updated.splitlines(keepends=True), fromfile=f"a/{rel_path}", tofile=f"b/{rel_path}"))
            return rel_path, diff or "(target snippet not found)"
        if tool_name == "git_commit":
            return "git repository", f'git add -A && git commit -m "{args.get("message", "")}"'
        if tool_name == "run_terminal":
            return self._project_root.name, f"$ {args.get('command', '')}"
        return tool_name, str(args)
