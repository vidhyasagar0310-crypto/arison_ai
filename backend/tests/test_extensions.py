from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from app.llm.cloud_router import HybridModelRouter
from app.tools.file_parsers import extract_zip_safely, parse_csv_bytes, parse_docx_bytes, parse_xlsx_bytes
from app.tools.host_bridge import HostAccessConfig, HostAccessError, HostBridge
from app.tools.sandbox import PolicyConfig, PolicyTiers, SandboxSecurityError, WorkspaceSandbox
from app.tools.web_fetch import html_to_clean_markdown


def test_zip_slip_is_strictly_blocked(tmp_path: Path) -> None:
    policy = PolicyConfig(default_profile="standard", profiles={"standard": PolicyTiers(auto=("read_file",), approve=("write_file",), block=())})
    sandbox = WorkspaceSandbox(tmp_path, "proj_zip", policy, restrict_index=1)
    bad_zip = sandbox.project_root / "malicious.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../escape.txt", "pwned")

    with pytest.raises(SandboxSecurityError, match="Zip-slip"):
        extract_zip_safely(sandbox, "malicious.zip")


def test_csv_docx_and_xlsx_parsers_work_deterministically() -> None:
    csv_out = parse_csv_bytes(b"item,price\nRice,65\nOil,140\n")
    assert "Rice | 65" in csv_out

    try:
        from docx import Document as DocxDocument

        buf = io.BytesIO()
        doc = DocxDocument()
        doc.add_paragraph("Arison OS Spec")
        doc.save(buf)
        assert "Arison OS Spec" in parse_docx_bytes(buf.getvalue())
    except ImportError:
        pass

    try:
        import openpyxl

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["SKU", "Stock"])
        ws.append(["A101", 42])
        xbuf = io.BytesIO()
        wb.save(xbuf)
        parsed = parse_xlsx_bytes(xbuf.getvalue())
        assert "A101 | 42" in parsed
    except ImportError:
        pass


def test_host_bridge_blocks_system_paths_and_respects_restrict_index_zero(tmp_path: Path) -> None:
    allowed_dir = tmp_path / "Documents"
    allowed_dir.mkdir()
    sample = allowed_dir / "notes.txt"
    sample.write_text("hello host", encoding="utf-8")

    cfg = HostAccessConfig(
        enabled=True,
        allowed_directories=(str(allowed_dir),),
        allowed_apps=("code",),
        blocked_directories=("C:/Windows", "/etc", "/System", "~/.ssh"),
        blocked_file_patterns=(".env", "*.key"),
    )
    state = {"restrict": 1}
    bridge = HostBridge(cfg, get_restrict_index=lambda: state["restrict"])

    # Allowlisted file works when restrict_index == 1
    assert bridge.read_host_file(str(sample)) == "hello host"

    # System directories & sensitive patterns permanently blocked
    for bad in ("C:/Windows/System32/cmd.exe", "/etc/passwd", str(allowed_dir / ".env"), str(allowed_dir / "prod.key")):
        with pytest.raises(HostAccessError):
            bridge.resolve_host_path(bad)

    # Disallowed app blocked
    with pytest.raises(HostAccessError):
        bridge.launch_app("powershell")

    # restrict_index == 0 disables ALL host bridge operations immediately
    state["restrict"] = 0
    with pytest.raises(HostAccessError, match="Restrict Index is 0"):
        bridge.list_host_files(str(allowed_dir))
    with pytest.raises(HostAccessError, match="Restrict Index is 0"):
        bridge.read_host_file(str(sample))


def test_6gb_vram_router_ceiling_and_html_markdown_cleaner() -> None:
    router = HybridModelRouter()
    assert router.local_token_ceiling == 8000
    d_local = router.decide_route("hybrid_auto", "Fix typo", "qwen3:8b-q4_K_M", estimated_tokens=7500)
    assert d_local.target == "local"
    d_cloud = router.decide_route("hybrid_auto", "Summarize repo", "qwen3:8b-q4_K_M", estimated_tokens=8500)
    assert d_cloud.target == "cloud"

    md = html_to_clean_markdown("<html><script>alert(1)</script><nav>Menu</nav><h1>Title</h1><p>Body text.</p></html>")
    assert "# Title" in md and "Body text." in md and "alert(1)" not in md
