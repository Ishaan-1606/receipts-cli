"""Compiler tests — TeX to PDF compilation."""

from __future__ import annotations

from pathlib import Path

from receipts.rewrite.compiler import CompileResult, compile_tex, find_tex_compiler


def test_find_tex_compiler_returns_string_or_none():
    result = find_tex_compiler()
    assert result is None or isinstance(result, str)


def test_compile_tex_no_compiler(tmp_path):
    tex = tmp_path / "test.tex"
    tex.write_text(r"\documentclass{article}\begin{document}hi\end{document}")

    result = compile_tex(tex, compiler=None)

    if find_tex_compiler() is None:
        assert not result.success
        assert "No TeX compiler" in (result.error or "")
    else:
        assert isinstance(result.success, bool)


def test_compile_tex_nonexistent_compiler(tmp_path):
    tex = tmp_path / "test.tex"
    tex.write_text(r"\documentclass{article}\begin{document}hi\end{document}")

    result = compile_tex(tex, compiler="nonexistent_compiler_xyz")

    assert not result.success
    assert result.tool_used == "nonexistent_compiler_xyz"


def test_compile_result_dataclass():
    r = CompileResult(
        success=True, pdf_path=Path("x.pdf"), tool_used="pdflatex", error=None
    )
    assert r.success
    assert r.pdf_path == Path("x.pdf")
