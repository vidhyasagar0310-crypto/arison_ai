from __future__ import annotations
import hashlib
import uuid
from dataclasses import dataclass
from typing import Any
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.models import Document, DocumentChunk
from app.rag.embedder import LocalCpuEmbedder

MEMORY_FILENAME = "project-memory.md"
MEMORY_MIME = "application/x-project-memory"


@dataclass(frozen=True)
class RetrievedChunk:
    document_id: str
    filename: str
    chunk_index: int
    content: str
    score: float
    metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"document_id": self.document_id, "filename": self.filename, "chunk_index": self.chunk_index, "content": self.content, "score": round(self.score, 4), "metadata": self.metadata}


async def retrieve_project_context(session: AsyncSession, embedder: LocalCpuEmbedder, project_id: uuid.UUID, query: str, top_k: int = 5, min_score: float = 0.35) -> list[RetrievedChunk]:
    query_vector = await embedder.embed_query(query)
    distance = DocumentChunk.embedding.cosine_distance(query_vector)
    similarity = (1.0 - distance).label("similarity")
    stmt = select(DocumentChunk, Document.filename, similarity).join(Document, DocumentChunk.document_id == Document.id).where(Document.project_id == project_id).order_by(distance.asc()).limit(top_k)
    rows = (await session.execute(stmt)).all()
    return [RetrievedChunk(str(c.document_id), str(f), c.chunk_index, c.content, float(s), dict(c.metadata_json)) for c, f, s in rows if float(s) >= min_score]


async def extract_and_save_project_memory(session: AsyncSession, embedder: LocalCpuEmbedder, project_id: uuid.UUID, user_message: str, assistant_reply: str, ollama_base_url: str, model_name: str = "qwen3:4b") -> str | None:
    llm = ChatOllama(model=model_name, base_url=ollama_base_url, temperature=0.0, keep_alive="5m")
    resp = await llm.ainvoke([
        SystemMessage(content="Extract ONLY durable architectural decisions, user preferences, or verified project facts as 1-3 concise bullet points. If none, reply with exactly: NONE"),
        HumanMessage(content=f"User: {user_message}\n\nAssistant: {assistant_reply[:1500]}"),
    ])
    extracted = str(resp.content).strip()
    if not extracted or extracted.upper() == "NONE":
        return None
    doc = await session.scalar(select(Document).where(Document.project_id == project_id, Document.filename == MEMORY_FILENAME))
    if doc is None:
        doc = Document(project_id=project_id, filename=MEMORY_FILENAME, source_path=f"memory://{project_id}", mime_type=MEMORY_MIME, checksum=hashlib.sha256(extracted.encode("utf-8")).hexdigest())
        session.add(doc)
        await session.flush()
    next_index = await session.scalar(select(func.coalesce(func.max(DocumentChunk.chunk_index), -1) + 1).where(DocumentChunk.document_id == doc.id)) or 0
    vector = await embedder.embed_query(extracted)
    session.add(DocumentChunk(document_id=doc.id, chunk_index=int(next_index), content=extracted, embedding=vector, metadata_json={"filename": MEMORY_FILENAME, "source_type": "memory"}))
    await session.commit()
    return extracted
