from __future__ import annotations
import subprocess
from app.tools.sandbox import WorkspaceSandbox


def _run_git(sandbox: WorkspaceSandbox, args: list[str]) -> str:
    result = subprocess.run(["git", *args], cwd=sandbox.project_root, capture_output=True, text=True, timeout=15, check=False)
    return (result.stdout + result.stderr).strip() or "(no output)"


def git_status(sandbox: WorkspaceSandbox) -> str:
    return _run_git(sandbox, ["status", "--short", "--branch"])


def git_diff(sandbox: WorkspaceSandbox, path: str | None = None) -> str:
    args = ["diff"]
    if path:
        resolved = sandbox.resolve_path(path)
        args.append(str(resolved.relative_to(sandbox.project_root)))
    return _run_git(sandbox, args)


def git_commit(sandbox: WorkspaceSandbox, message: str) -> str:
    if not message.strip():
        return "Commit message cannot be empty"
    _run_git(sandbox, ["add", "-A"])
    return _run_git(sandbox, ["commit", "-m", message.strip()])
