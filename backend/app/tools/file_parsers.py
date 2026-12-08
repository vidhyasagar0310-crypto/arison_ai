from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path

from pypdf import PdfReader

from app.tools.sandbox import SandboxSecurityError, WorkspaceSandbox

SUPPORTED_TEXT_EXTENSIONS = frozenset({".md", ".txt", ".py", ".ts", ".tsx", ".js", ".jsx", ".json", ".yaml", ".yml", ".sql", ".css", ".html", ".csv"})
SUPPORTED_ALL_EXTENSIONS = SUPPORTED_TEXT_EXTENSIONS | frozenset({".pdf", ".docx", ".xlsx", ".zip"})


def parse_docx_bytes(raw_bytes: bytes) -> str:
    from docx import Document as DocxDocument

    doc = DocxDocument(io.BytesIO(raw_bytes))
    parts: list[str] = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def parse_xlsx_bytes(raw_bytes: bytes) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
    sections: list[str] = []
    for name in wb.sheetnames:
        ws = wb[name]
        rows_out = [f"## Sheet: {name}"]
        for row in ws.iter_rows(values_only=True):
            vals = ["" if v is None else str(v) for v in row]
            if any(vals):
                rows_out.append(" | ".join(vals))
        sections.append("\n".join(rows_out))
    wb.close()
    return "\n\n".join(sections)


def parse_csv_bytes(raw_bytes: bytes) -> str:
    text = raw_bytes.decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(text))
    return "\n".join(" | ".join(row) for row in reader if any(cell.strip() for cell in row))


def extract_zip_safely(sandbox: WorkspaceSandbox, zip_rel_path: str, dest_rel_dir: str = "extracted") -> list[str]:
    """Extract a ZIP archive strictly inside WorkspaceSandbox with zip-slip path validation."""
    zip_path = sandbox.resolve_path(zip_rel_path)
    if not zip_path.is_file():
        raise FileNotFoundError(f"ZIP file not found: {zip_rel_path}")
    dest_root = sandbox.resolve_path(dest_rel_dir)
    dest_root.mkdir(parents=True, exist_ok=True)

    extracted: list[str] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            member = info.filename
            if member.startswith("/") or member.startswith("\\") or ".." in Path(member).parts:
                raise SandboxSecurityError(f"Zip-slip traversal blocked: '{member}'")
            rel_target = f"{dest_rel_dir.rstrip('/')}/{member}"
            safe_target = sandbox.resolve_path(rel_target)
            if info.is_dir():
                safe_target.mkdir(parents=True, exist_ok=True)
                continue
            safe_target.parent.mkdir(parents=True, exist_ok=True)
            safe_target.write_bytes(zf.read(info))
            extracted.append(safe_target.relative_to(sandbox.project_root).as_posix())
    return extracted


def extract_file_text(filename: str, raw_bytes: bytes) -> tuple[str, str]:
    """Return (mime_type, extracted_text) for PDF, DOCX, XLSX, CSV, ZIP, or plain text/code."""
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = [f"[Page {i}]\n{(p.extract_text() or '').strip()}" for i, p in enumerate(reader.pages, 1) if (p.extract_text() or "").strip()]
        return "application/pdf", "\n\n".join(pages)
    if ext == ".docx":
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document", parse_docx_bytes(raw_bytes)
    if ext == ".xlsx":
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", parse_xlsx_bytes(raw_bytes)
    if ext == ".csv":
        return "text/csv", parse_csv_bytes(raw_bytes)
    if ext == ".zip":
        blocks: list[str] = []
        with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                if info.filename.startswith("/") or ".." in Path(info.filename).parts:
                    raise SandboxSecurityError(f"Zip-slip entry blocked: '{info.filename}'")
                inner_ext = Path(info.filename).suffix.lower()
                if inner_ext in SUPPORTED_TEXT_EXTENSIONS:
                    blocks.append(f"### {info.filename}\n{zf.read(info).decode('utf-8', errors='replace')[:4000]}")
        return "application/zip", "\n\n".join(blocks)
    if ext not in SUPPORTED_TEXT_EXTENSIONS:
        raise ValueError(f"Unsupported file extension: '{ext}'")
    mime = "text/markdown" if ext == ".md" else "text/plain"
    return mime, raw_bytes.decode("utf-8", errors="replace")
