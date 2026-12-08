from __future__ import annotations

from pathlib import Path
from typing import Literal, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ConfigLoadError(RuntimeError):
    """Raised when a YAML agent or model config cannot be parsed or validated."""


class AgentConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    slug: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=120)
    default_model: str = Field(min_length=1, max_length=80)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    allowed_tools: tuple[str, ...] = ()
    system_prompt: str = Field(min_length=1)
    external_endpoint: str | None = None
    external_api_key_env: str | None = None
    source_file: str = ""


class ModelConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    slug: str = Field(min_length=1, max_length=80)
    provider: Literal["ollama", "anthropic", "gemini", "deepseek", "openrouter"]
    model_name: str = Field(min_length=1, max_length=160)
    is_local: bool = True
    vram_gb: float | None = Field(default=None, ge=0.0)
    context_window: int = Field(default=16384, ge=512)
    base_url: str | None = None
    fallback_model: str | None = None
    source_file: str = ""


TConfig = TypeVar("TConfig", AgentConfig, ModelConfig)


class ConfigRegistry:
    def __init__(self, configs_dir: Path) -> None:
        self._configs_dir = configs_dir
        self._agents: dict[str, AgentConfig] = {}
        self._models: dict[str, ModelConfig] = {}
        self.reload()

    @property
    def configs_dir(self) -> Path:
        return self._configs_dir

    def reload(self) -> None:
        self._agents = self._load_directory(self._configs_dir / "agents", AgentConfig)
        self._models = self._load_directory(self._configs_dir / "models", ModelConfig)

    def _load_directory(self, directory: Path, schema: type[TConfig]) -> dict[str, TConfig]:
        if not directory.exists():
            raise ConfigLoadError(f"Config directory not found: {directory}")
        loaded: dict[str, TConfig] = {}
        for path in sorted(directory.glob("*.yaml")):
            item = self._parse_yaml_file(path, schema)
            if item.slug in loaded:
                raise ConfigLoadError(f"Duplicate config slug '{item.slug}' found in {path}")
            loaded[item.slug] = item
        return loaded

    def _parse_yaml_file(self, path: Path, schema: type[TConfig]) -> TConfig:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise ConfigLoadError(f"Failed reading YAML file {path}") from exc
        if not isinstance(data, dict):
            raise ConfigLoadError(f"Expected mapping in YAML file {path}")
        try:
            return schema.model_validate({**data, "source_file": str(path)})
        except ValidationError as exc:
            raise ConfigLoadError(f"Invalid schema in {path}: {exc}") from exc

    @property
    def agents(self) -> dict[str, AgentConfig]:
        return dict(self._agents)

    @property
    def models(self) -> dict[str, ModelConfig]:
        return dict(self._models)

    def get_agent(self, slug: str) -> AgentConfig:
        try:
            return self._agents[slug]
        except KeyError as exc:
            raise ConfigLoadError(f"Unknown agent slug: '{slug}'") from exc

    def get_model(self, slug: str) -> ModelConfig:
        try:
            return self._models[slug]
        except KeyError as exc:
            raise ConfigLoadError(f"Unknown model slug: '{slug}'") from exc
