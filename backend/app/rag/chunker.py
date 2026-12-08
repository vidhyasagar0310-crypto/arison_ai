from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from app.tools.file_parsers import SUPPORTED_ALL_EXTENSIONS, SUPPORTED_TEXT_EXTENSIONS, extract_file_text


@dataclass(frozen=True)
class TextChunk:
    chunk_index: int
    content: str
    metadata: dict[str, Any]


def chunk_text_with_lines(text: str, filename: str, max_chars: int = 1000, overlap_lines: int = 3, extra_meta: dict[str, Any] | None = None) -> list[TextChunk]:
    lines = text.splitlines()
    if not lines:
        return []
    chunks: list[TextChunk] = []
    start_idx = 0
    chunk_num = 0
    base_meta = extra_meta or {}
    while start_idx < len(lines):
        current_lines: list[str] = []
        char_count = 0
        end_idx = start_idx
        while end_idx < len(lines):
            line = lines[end_idx]
            projected = char_count + len(line) + 1
            if current_lines and projected > max_chars:
                break
            current_lines.append(line)
            char_count = projected
            end_idx += 1
        content = "\n".join(current_lines).strip()
        if content:
            chunks.append(TextChunk(chunk_index=chunk_num, content=content, metadata={**base_meta, "filename": filename, "start_line": start_idx + 1, "end_line": end_idx}))
            chunk_num += 1
        if end_idx >= len(lines):
            break
        start_idx = max(start_idx + 1, end_idx - overlap_lines)
    return chunks


def extract_and_chunk_bytes(filename: str, raw_bytes: bytes, max_chars: int = 1000) -> tuple[str, list[TextChunk]]:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        reader = PdfReader(io.BytesIO(raw_bytes))
        all_chunks: list[TextChunk] = []
        running_idx = 0
        for page_num, page in enumerate(reader.pages, start=1):
            page_text = (page.extract_text() or "").strip()
            if not page_text:
                continue
            for item in chunk_text_with_lines(page_text, filename=filename, max_chars=max_chars, overlap_lines=2, extra_meta={"page": page_num, "source_type": "pdf"}):
                all_chunks.append(TextChunk(chunk_index=running_idx, content=item.content, metadata=item.metadata))
                running_idx += 1
        return "application/pdf", all_chunks

    if ext not in SUPPORTED_ALL_EXTENSIONS:
        raise ValueError(f"Unsupported file extension: '{ext}'")

    mime, extracted_text = extract_file_text(filename, raw_bytes)
    chunks = chunk_text_with_lines(extracted_text, filename=filename, max_chars=max_chars, extra_meta={"source_type": ext.lstrip(".")})
    return mime, chunks


__all__ = ["SUPPORTED_ALL_EXTENSIONS", "SUPPORTED_TEXT_EXTENSIONS", "TextChunk", "chunk_text_with_lines", "extract_and_chunk_bytes"]
