from __future__ import annotations
from pathlib import Path
import pytest
from app.core.loader import ConfigLoadError, ConfigRegistry


def test_registry_loads_valid_configs(tmp_path: Path) -> None:
    (tmp_path / "agents").mkdir()
    (tmp_path / "models").mkdir()
    (tmp_path / "agents" / "assistant.yaml").write_text("slug: assistant\nname: Arison\nrole: Partner\ndefault_model: qwen3-4b\nsystem_prompt: Calm.\n", encoding="utf-8")
    (tmp_path / "models" / "qwen3-4b.yaml").write_text("slug: qwen3-4b\nprovider: ollama\nmodel_name: qwen3:4b\nis_local: true\nvram_gb: 3.2\n", encoding="utf-8")
    registry = ConfigRegistry(tmp_path)
    assert registry.get_agent("assistant").name == "Arison"
    assert registry.get_model("qwen3-4b").vram_gb == 3.2


@pytest.mark.parametrize("bad_yaml", ["just a string", "slug: missing_fields"])
def test_registry_rejects_invalid_agent_yaml(tmp_path: Path, bad_yaml: str) -> None:
    (tmp_path / "agents").mkdir()
    (tmp_path / "models").mkdir()
    (tmp_path / "agents" / "broken.yaml").write_text(bad_yaml, encoding="utf-8")
    with pytest.raises(ConfigLoadError):
        ConfigRegistry(tmp_path)
