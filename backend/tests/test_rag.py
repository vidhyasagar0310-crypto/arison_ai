from __future__ import annotations
import pytest
from app.rag.chunker import chunk_text_with_lines, extract_and_chunk_bytes


def test_chunker_preserves_line_numbers_and_overlap() -> None:
    source = "\n".join(f"line_{i} = {i}" for i in range(1, 21))
    chunks = chunk_text_with_lines(source, filename="app.py", max_chars=70, overlap_lines=2)
    assert len(chunks) >= 2
    assert chunks[0].metadata["start_line"] == 1
    assert chunks[1].metadata["start_line"] < chunks[0].metadata["end_line"]


def test_chunker_rejects_unsupported_extension() -> None:
    with pytest.raises(ValueError, match="Unsupported file extension"):
        extract_and_chunk_bytes("archive.exe", b"binary")
