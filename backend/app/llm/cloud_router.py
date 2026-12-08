from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

import litellm

RoutingMode = Literal["local_only", "hybrid_auto", "cloud_parallel"]
RouteTarget = Literal["local", "cloud"]


class CloudRoutingError(RuntimeError):
    """Raised when all configured cloud LLM calls fail."""


@dataclass(frozen=True)
class RouteDecision:
    target: RouteTarget
    model_name: str
    allow_parallel: bool
    reason: str


class HybridModelRouter:
    """6GB-VRAM-tuned router: local Ollama up to 8000 tokens, cloud escalation to Claude/Gemini/DeepSeek."""

    _COMPLEX_HINTS = ("research", "compare", "full-stack", "backend and frontend", "refactor entire", "architecture plan")

    def __init__(
        self,
        primary_cloud_model: str = "gemini/gemini-2.5-flash",
        claude_model: str = "anthropic/claude-sonnet-4-5",
        fallback_cloud_model: str = "deepseek/deepseek-chat",
        local_token_ceiling: int = 8000,
    ) -> None:
        self._primary_cloud = primary_cloud_model
        self._claude_model = claude_model
        self._fallback_cloud = fallback_cloud_model
        self._local_token_ceiling = local_token_ceiling

    @property
    def local_token_ceiling(self) -> int:
        return self._local_token_ceiling

    def _preferred_cloud_chain(self, preferred_model: str | None = None) -> list[str]:
        chain: list[str] = []
        if preferred_model:
            chain.append(preferred_model)
        if os.getenv("ANTHROPIC_API_KEY") and self._claude_model not in chain:
            chain.append(self._claude_model)
        for model in (self._primary_cloud, self._fallback_cloud):
            if model not in chain:
                chain.append(model)
        return chain

    def decide_route(
        self,
        mode: RoutingMode,
        prompt: str,
        local_model_name: str,
        *,
        requires_parallel: bool = False,
        estimated_tokens: int = 0,
        preferred_cloud_model: str | None = None,
    ) -> RouteDecision:
        if mode == "local_only":
            return RouteDecision("local", local_model_name, False, "Local Only mode enforces single-model sequential GPU execution")

        cloud_pick = self._preferred_cloud_chain(preferred_cloud_model)[0]
        if mode == "cloud_parallel":
            return RouteDecision("cloud", cloud_pick, True, "Cloud Parallel mode explicitly selected")

        if requires_parallel or estimated_tokens > self._local_token_ceiling or any(h in prompt.lower() for h in self._COMPLEX_HINTS):
            return RouteDecision("cloud", cloud_pick, True, f"Escalated to {cloud_pick} for parallel/long-context reasoning")

        return RouteDecision("local", local_model_name, False, "Fast/private task routed to local Ollama (6GB VRAM)")

    async def complete_cloud(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        preferred_model: str | None = None,
    ) -> str:
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
        last_error: Exception | None = None
        chain = self._preferred_cloud_chain(preferred_model)
        for model in chain:
            try:
                response = await litellm.acompletion(model=model, messages=messages, temperature=temperature)
                return str(response.choices[0].message.content or "").strip()
            except Exception as exc:
                last_error = exc
        raise CloudRoutingError(f"All cloud models failed ({', '.join(chain)})") from last_error
