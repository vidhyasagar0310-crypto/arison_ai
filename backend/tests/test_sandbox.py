from __future__ import annotations
from pathlib import Path
import pytest
from app.tools.sandbox import PolicyConfig, PolicyTiers, SandboxSecurityError, WorkspaceSandbox


@pytest.fixture
def sandbox(tmp_path: Path) -> WorkspaceSandbox:
    policy = PolicyConfig(
        tiers=PolicyTiers(auto=("read_file", "list_files", "web_search"), approve=("write_file", "run_terminal"), block=("delete_system_file",)),
        blocked_path_patterns=(".env", "*.key"),
        blocked_command_patterns=("rm -rf", "shutdown"),
    )
    return WorkspaceSandbox(tmp_path, "proj_1", policy)


@pytest.mark.parametrize("bad_path", ["../outside.txt", "/etc/passwd", ".env", "secrets.key"])
def test_sandbox_blocks_traversal_and_secrets(sandbox: WorkspaceSandbox, bad_path: str) -> None:
    with pytest.raises(SandboxSecurityError):
        sandbox.resolve_path(bad_path)
    assert sandbox.classify_tool("read_file", {"path": bad_path}) == "block"


def test_sandbox_blocks_tier3_terminal_commands(sandbox: WorkspaceSandbox) -> None:
    assert sandbox.classify_tool("run_terminal", {"command": "rm -rf /"}) == "block"
    assert sandbox.classify_tool("run_terminal", {"command": "pytest -q"}) == "approve"
    assert sandbox.classify_tool("web_search", {"query": "fastapi"}) == "auto"
