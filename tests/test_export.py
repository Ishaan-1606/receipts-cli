"""PDF export tests — markdown via pure Python, TeX via detected compiler."""

from __future__ import annotations

import pytest

from receipts.errors import ReceiptsError
from receipts.export import export_markdown_pdf, export_tex_pdf, export_to_pdf

SAMPLE_MD = """# Interview Defense Dossier — Test

*Generated 2026-07-13*

## Projects

### [VERIFIED] Built the backend with FastAPI.

**Evidence in your code:**
- `backend/app/main.py` :: `create_app` (lines 10–42)

**Questions to expect:**
1. How did you structure the routers?

> A strong honest answer with `inline code` and **bold** text.

| Col A | Col B |
|-------|-------|
| 1     | 2     |
"""


def test_markdown_exports_real_pdf(tmp_path):
    md = tmp_path / "dossier.md"
    md.write_text(SAMPLE_MD, encoding="utf-8")

    result = export_markdown_pdf(md)

    assert result.success
    assert result.pdf_path == tmp_path / "dossier.pdf"
    content = result.pdf_path.read_bytes()
    assert content.startswith(b"%PDF")
    assert len(content) > 1000


def test_markdown_custom_output_path(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text("# Title\n\nBody.", encoding="utf-8")
    out = tmp_path / "custom" / "out.pdf"
    out.parent.mkdir()

    result = export_markdown_pdf(md, out)

    assert result.success
    assert result.pdf_path == out
    assert out.read_bytes().startswith(b"%PDF")


def test_dispatch_by_extension(tmp_path):
    md = tmp_path / "x.md"
    md.write_text("# Hi", encoding="utf-8")

    result = export_to_pdf(md)

    assert result.success
    assert result.tool_used == "xhtml2pdf"


def test_unknown_extension_raises(tmp_path):
    docx = tmp_path / "x.docx"
    docx.write_text("nope", encoding="utf-8")

    with pytest.raises(ReceiptsError, match="supported: .md, .tex"):
        export_to_pdf(docx)


def test_tex_without_compiler_gives_actionable_error(tmp_path, monkeypatch):
    import receipts.rewrite.compiler as compiler_mod

    monkeypatch.setattr(compiler_mod, "find_tex_compiler", lambda: None)
    tex = tmp_path / "resume.tex"
    tex.write_text(r"\documentclass{article}\begin{document}hi\end{document}")

    result = export_tex_pdf(tex)

    assert not result.success
    assert "tectonic" in (result.error or "")


def test_tectonic_in_compiler_candidates():
    """tectonic must be probed — it's the easiest single-binary install."""
    import inspect

    from receipts.rewrite.compiler import find_tex_compiler

    source = inspect.getsource(find_tex_compiler)
    assert "tectonic" in source
