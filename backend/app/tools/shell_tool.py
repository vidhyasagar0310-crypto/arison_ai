from __future__ import annotations
import shlex
import subprocess
from app.tools.sandbox import SandboxSecurityError, WorkspaceSandbox


def run_terminal(sandbox: WorkspaceSandbox, command: str) -> str:
    if sandbox.is_command_blocked(command):
        raise SandboxSecurityError(f"Blocked by Tier 3 policy: {command}")
    try:
        tokens = shlex.split(command)
    except ValueError as exc:
        return f"Invalid command syntax: {exc}"
    if not tokens:
        return "Empty command"
    try:
        result = subprocess.run(tokens, cwd=sandbox.project_root, capture_output=True, text=True, timeout=20, shell=False, check=False)
    except FileNotFoundError:
        return f"Command not found: {tokens[0]}"
    except subprocess.TimeoutExpired:
        return "Command timed out after 20 seconds"
    combined = f"{result.stdout}{result.stderr}".strip()
    return f"[exit={result.returncode}]\n{combined[:4000]}"
