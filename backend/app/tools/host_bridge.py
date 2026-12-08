from __future__ import annotations

import fnmatch
import subprocess
from collections.abc import Callable
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.tools.file_parsers import extract_file_text


class HostAccessError(PermissionError):
    """Raised when a host filesystem or app request violates host_access.yaml or restrict_index."""


class HostAccessConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    enabled: bool = True
    allowed_directories: tuple[str, ...] = ()
    allowed_apps: tuple[str, ...] = ()
    blocked_directories: tuple[str, ...] = ()
    blocked_file_patterns: tuple[str, ...] = ()


def load_host_access_config(path: Path) -> HostAccessConfig:
    if not path.exists():
        return HostAccessConfig(enabled=False)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid host access config in {path}")
    return HostAccessConfig.model_validate(data)


class HostBridge:
    """Allowlisted laptop filesystem & app bridge, permanently disabled when restrict_index == 0."""

    def __init__(self, config: HostAccessConfig, get_restrict_index: Callable[[], int]) -> None:
        self._config = config
        self._get_restrict_index = get_restrict_index
        self._allowed_roots = [Path(d).expanduser().resolve() for d in config.allowed_directories]
        self._blocked_roots = [Path(d).expanduser().resolve() for d in config.blocked_directories]
        self._blocked_raw_prefixes = [d.replace("\\", "/").lower().rstrip("/") for d in config.blocked_directories]

    def _assert_enabled(self) -> None:
        if not self._config.enabled:
            raise HostAccessError("Host Bridge is disabled in configs/host_access.yaml")
        if self._get_restrict_index() == 0:
            raise HostAccessError("Host Bridge is automatically disabled when Restrict Index is 0 (Locked)")

    def resolve_host_path(self, raw_path: str) -> Path:
        self._assert_enabled()
        normalized_raw = raw_path.replace("\\", "/").lower()
        for prefix in self._blocked_raw_prefixes:
            if not prefix.startswith("~") and (normalized_raw == prefix or normalized_raw.startswith(prefix + "/")):
                raise HostAccessError(f"Blocked OS/system directory: '{raw_path}'")

        candidate = Path(raw_path).expanduser().resolve()
        for blocked in self._blocked_roots:
            if candidate == blocked or candidate.is_relative_to(blocked):
                raise HostAccessError(f"Blocked OS/system directory: '{raw_path}'")

        for pat in self._config.blocked_file_patterns:
            if fnmatch.fnmatch(candidate.name, pat):
                raise HostAccessError(f"Blocked sensitive file pattern: '{candidate.name}'")

        if not any(candidate == root or candidate.is_relative_to(root) for root in self._allowed_roots):
            raise HostAccessError(f"Path is outside allowlisted host folders: '{raw_path}'")
        return candidate

    def list_host_files(self, directory: str) -> str:
        target = self.resolve_host_path(directory)
        if not target.is_dir():
            return f"Not a directory: {directory}"
        items = sorted(f"{p.name}{'/' if p.is_dir() else ''}" for p in target.iterdir())
        return "\n".join(items[:200]) if items else "(empty directory)"

    def read_host_file(self, path: str) -> str:
        target = self.resolve_host_path(path)
        if not target.is_file():
            return f"File not found: {path}"
        if target.suffix.lower() in (".pdf", ".docx", ".xlsx", ".csv", ".zip"):
            _mime, text = extract_file_text(target.name, target.read_bytes())
            return text[:15000]
        return target.read_text(encoding="utf-8", errors="replace")[:15000]

    def write_host_file(self, path: str, content: str) -> str:
        target = self.resolve_host_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} characters to host file {target.name}"

    def launch_app(self, app_name: str, args: list[str] | None = None) -> str:
        self._assert_enabled()
        cleaned = app_name.strip()
        if cleaned not in self._config.allowed_apps:
            raise HostAccessError(f"App '{cleaned}' is not in host_access.yaml allowed_apps")
        cmd = [cleaned, *(args or [])]
        try:
            subprocess.Popen(cmd, shell=False)
        except FileNotFoundError as exc:
            return f"App executable not found on PATH: {cleaned} ({exc})"
        return f"Launched allowlisted app: {cleaned}"
