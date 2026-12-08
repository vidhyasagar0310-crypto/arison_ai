from __future__ import annotations
import httpx
from app.db.models import EMBEDDING_DIM


class EmbeddingError(RuntimeError):
    """Raised when Ollama embedding generation fails or returns wrong dimensions."""


class LocalCpuEmbedder:
    def __init__(self, base_url: str = "http://localhost:11434", model: str = "nomic-embed-text", timeout_s: float = 30.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_s

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        payload = {"model": self._model, "input": texts, "options": {"num_gpu": 0}, "keep_alive": "2m"}
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(f"{self._base_url}/api/embed", json=payload)
                response.raise_for_status()
                body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise EmbeddingError(f"Failed calling Ollama embed API: {exc}") from exc
        embeddings = body.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            raise EmbeddingError("Unexpected embedding batch shape from Ollama")
        for vec in embeddings:
            if len(vec) != EMBEDDING_DIM:
                raise EmbeddingError(f"Expected {EMBEDDING_DIM}-dim vector, got {len(vec)}")
        return embeddings

    async def embed_query(self, query: str) -> list[float]:
        return (await self.embed_texts([query]))[0]
