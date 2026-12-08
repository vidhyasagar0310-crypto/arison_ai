from __future__ import annotations
import hashlib
import uuid
from pathlib import Path
from typing import Any
from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from app.db.models import Document, DocumentChunk, Project
from app.rag.chunker import SUPPORTED_TEXT_EXTENSIONS, extract_and_chunk_bytes
from app.rag.embedder import EmbeddingError, LocalCpuEmbedder
from app.rag.retriever import retrieve_project_context

router = APIRouter(prefix="/api/projects/{project_id}/docs", tags=["knowledge"])


class SearchRequest(BaseModel):
    query: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1, le=15)


async def _upsert_document_chunks(request: Request, project_id: uuid.UUID, filename: str, source_path: str, raw_bytes: bytes) -> dict[str, Any]:
    try:
        mime_type, chunks = extract_and_chunk_bytes(filename, raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not chunks:
        raise HTTPException(status_code=400, detail="No extractable text found in file")
    embedder: LocalCpuEmbedder = request.app.state.embedder
    try:
        vectors = await embedder.embed_texts([c.content for c in chunks])
    except EmbeddingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    checksum = hashlib.sha256(raw_bytes).hexdigest()
    async with request.app.state.session_factory() as session:
        project = await session.get(Project, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
        existing = await session.scalar(select(Document).where(Document.project_id == project_id, Document.filename == filename))
        if existing is not None:
            await session.delete(existing)
            await session.flush()
        doc = Document(project_id=project_id, filename=filename, source_path=source_path, mime_type=mime_type, checksum=checksum)
        session.add(doc)
        await session.flush()
        for chunk, vec in zip(chunks, vectors, strict=True):
            session.add(DocumentChunk(document_id=doc.id, chunk_index=chunk.chunk_index, content=chunk.content, embedding=vec, metadata_json=chunk.metadata))
        await session.commit()
        return {"id": str(doc.id), "filename": doc.filename, "mime_type": doc.mime_type, "chunk_count": len(chunks)}


@router.post("/upload")
async def upload_document(request: Request, project_id: uuid.UUID, file: UploadFile = File(...)) -> dict[str, Any]:
    filename = file.filename or "untitled.txt"
    return await _upsert_document_chunks(request, project_id, filename, f"upload://{filename}", await file.read())


@router.post("/index-workspace")
async def index_workspace_files(request: Request, project_id: uuid.UUID) -> dict[str, Any]:
    async with request.app.state.session_factory() as session:
        project = await session.get(Project, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
        workspace_root = Path(project.workspace_path).resolve()
    if not workspace_root.exists():
        raise HTTPException(status_code=404, detail=f"Project workspace directory not found: {workspace_root}")
    indexed: list[dict[str, Any]] = []
    for path in sorted(workspace_root.rglob("*")):
        if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts or path.suffix.lower() not in SUPPORTED_TEXT_EXTENSIONS:
            continue
        raw_bytes = path.read_bytes()
        if not raw_bytes.strip():
            continue
        rel_name = path.relative_to(workspace_root).as_posix()
        indexed.append(await _upsert_document_chunks(request, project_id, rel_name, str(path), raw_bytes))
    return {"indexed_count": len(indexed), "documents": indexed}


@router.get("")
async def list_documents(request: Request, project_id: uuid.UUID) -> dict[str, Any]:
    async with request.app.state.session_factory() as session:
        stmt = select(Document.id, Document.filename, Document.mime_type, Document.created_at, func.count(DocumentChunk.id).label("chunk_count")).outerjoin(DocumentChunk, DocumentChunk.document_id == Document.id).where(Document.project_id == project_id).group_by(Document.id).order_by(Document.created_at.desc())
        rows = (await session.execute(stmt)).all()
    return {"documents": [{"id": str(r.id), "filename": r.filename, "mime_type": r.mime_type, "chunk_count": int(r.chunk_count), "created_at": r.created_at.isoformat()} for r in rows]}


@router.delete("/{doc_id}")
async def delete_document(request: Request, project_id: uuid.UUID, doc_id: uuid.UUID) -> dict[str, str]:
    async with request.app.state.session_factory() as session:
        result = await session.execute(delete(Document).where(Document.id == doc_id, Document.project_id == project_id))
        await session.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"status": "deleted", "id": str(doc_id)}


@router.post("/search")
async def search_documents(request: Request, project_id: uuid.UUID, body: SearchRequest) -> dict[str, Any]:
    async with request.app.state.session_factory() as session:
        chunks = await retrieve_project_context(session=session, embedder=request.app.state.embedder, project_id=project_id, query=body.query, top_k=body.top_k)
    return {"results": [c.to_dict() for c in chunks]}
