from __future__ import annotations

from pathlib import Path

from app.tools.file_parsers import extract_file_text
from app.tools.sandbox import WorkspaceSandbox


def list_files(sandbox: WorkspaceSandbox, path: str = ".") -> str:
    target = sandbox.resolve_path(path)
    if not target.is_dir():
        return f"Not a directory: {path}"
    entries = sorted(
        f"{item.relative_to(sandbox.project_root).as_posix()}{'/' if item.is_dir() else ''}"
        for item in target.rglob("*")
        if ".git" not in item.parts and "__pycache__" not in item.parts
    )
    return "\n".join(entries[:200]) if entries else "(empty workspace)"


def read_file(sandbox: WorkspaceSandbox, path: str) -> str:
    target = sandbox.resolve_path(path)
    if not target.is_file():
        return f"File not found: {path}"
    ext = Path(path).suffix.lower()
    if ext in (".pdf", ".docx", ".xlsx", ".csv", ".zip"):
        _mime, text = extract_file_text(target.name, target.read_bytes())
        return text[:15000]
    return target.read_text(encoding="utf-8", errors="replace")


def write_file(sandbox: WorkspaceSandbox, path: str, content: str) -> str:
    target = sandbox.resolve_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"Wrote {len(content)} characters to {path}"


def edit_file(sandbox: WorkspaceSandbox, path: str, old_text: str, new_text: str) -> str:
    target = sandbox.resolve_path(path)
    if not target.is_file():
        return f"File not found: {path}"
    original = target.read_text(encoding="utf-8")
    if old_text not in original:
        return f"Exact match for old_text not found in {path}"
    target.write_text(original.replace(old_text, new_text, 1), encoding="utf-8")
    return f"Updated {path} successfully"
