from __future__ import annotations
import pytest
from app.llm.cloud_router import HybridModelRouter
from app.orchestrator.graph import TOOL_SPECS, _extract_error_lines


@pytest.mark.parametrize(("mode", "requires_parallel", "expected_target", "expected_parallel"), [("local_only", True, "local", False), ("hybrid_auto", False, "local", False), ("hybrid_auto", True, "cloud", True), ("cloud_parallel", False, "cloud", True)])
def test_hybrid_router_enforces_gpu_safety(mode: str, requires_parallel: bool, expected_target: str, expected_parallel: bool) -> None:
    router = HybridModelRouter()
    decision = router.decide_route(mode=mode, prompt="Explain decorators", local_model_name="qwen3:4b", requires_parallel=requires_parallel)  # type: ignore[arg-type]
    assert decision.target == expected_target
    assert decision.allow_parallel is expected_parallel


def test_web_search_is_registered_in_tool_specs() -> None:
    assert "web_search" in TOOL_SPECS


def test_extract_error_lines_filters_passing_noise() -> None:
    raw = "collected 4 items\n...\nFAILED tests/test_app.py::test_sum\nAssertionError: 2 != 3\n"
    filtered = _extract_error_lines(raw)
    assert "AssertionError" in filtered
    assert "collected 4 items" not in filtered
