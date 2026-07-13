"""Tests for receipts.tui.rewrite_app — rewrite pipeline TUI."""

from __future__ import annotations

from receipts.tui.rewrite_app import RewriteApp


def test_rewrite_app_instantiates(tmp_path):
    tex = tmp_path / "resume.tex"
    tex.write_text("test", encoding="utf-8")
    source = tmp_path / "src"
    source.mkdir()

    app = RewriteApp(tex, source)
    assert app.resume_path == tex
    assert app.source_path == source
    assert app.threshold == 0.5
    assert app.sections is None
    assert app.output_path is None
    assert app.compile_pdf is False
    assert app.jd_path is None


def test_rewrite_app_with_options(tmp_path):
    tex = tmp_path / "resume.tex"
    tex.write_text("test", encoding="utf-8")
    source = tmp_path / "src"
    source.mkdir()
    out = tmp_path / "out.tex"
    jd = tmp_path / "jd.txt"
    jd.write_text("test jd", encoding="utf-8")

    app = RewriteApp(
        tex,
        source,
        threshold=0.7,
        sections=["project"],
        output_path=out,
        compile_pdf=True,
        jd_path=jd,
    )
    assert app.threshold == 0.7
    assert app.sections == ["project"]
    assert app.output_path == out
    assert app.compile_pdf is True
    assert app.jd_path == jd


def test_rewrite_app_has_bindings(tmp_path):
    tex = tmp_path / "resume.tex"
    tex.write_text("test", encoding="utf-8")
    source = tmp_path / "src"
    source.mkdir()

    app = RewriteApp(tex, source)

    binding_keys = [b[0] for b in app.BINDINGS]
    assert "q" in binding_keys
    assert "c" in binding_keys
    assert "r" in binding_keys
    assert "o" in binding_keys
    assert "l" in binding_keys
