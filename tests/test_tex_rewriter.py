"""TeX rewriter tests — surgical bullet replacement in .tex files."""

from __future__ import annotations

from pathlib import Path

from receipts.rewrite.tex_rewriter import (
    _find_item_spans,
    _match_rewrite,
    _plain_to_tex_bullet,
    rewrite_tex,
)
from receipts.verify.rewriter import RewriteResult

SAMPLE_TEX = r"""
\begin{document}
\section{\textcolor{heading}{Projects}}
\begin{twocolentry}{\textcolor{subtle}{2025}}
    \textbf{My Project} \enspace{\small\textbar}\enspace Cool Thing
\end{twocolentry}
\begin{onecolentry}
    \begin{highlights}
        \item Built \textbf{12 FastAPI} microservices, cut errors by \textbf{40\%}.
        \item Deployed on \textbf{Docker} with \textbf{PostgreSQL}.
        \item Achieved \textbf{sub-2s} latency via SSE.
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Education}}
\begin{twocolentry}{\textcolor{subtle}{2026}}
    \textbf{VIT Chennai} \enspace{\small\textbar}\enspace B.Tech CS
\end{twocolentry}
\end{document}
"""


def _rw(original: str, rewritten: str) -> RewriteResult:
    return RewriteResult(original=original, rewritten=rewritten, explanation="test")


def test_find_item_spans():
    spans = _find_item_spans(SAMPLE_TEX)
    assert len(spans) == 3
    assert "FastAPI" in spans[0][2]
    assert "Docker" in spans[1][2]
    assert "latency" in spans[2][2]


def test_match_rewrite_exact():
    rw = _rw("Deployed on Docker with PostgreSQL.", "Deployed on Docker.")
    result = _match_rewrite("Deployed on Docker with PostgreSQL.", [rw])
    assert result is not None
    assert result.rewritten == "Deployed on Docker."


def test_match_rewrite_no_match():
    rw = _rw("Something completely different.", "Changed.")
    result = _match_rewrite("Deployed on Docker with PostgreSQL.", [rw])
    assert result is None


def test_match_rewrite_skips_unchanged():
    rw = _rw("Same text.", "Same text.")
    result = _match_rewrite("Same text.", [rw])
    assert result is None


def test_plain_to_tex_bullet_escapes():
    assert "\\%" in _plain_to_tex_bullet("reduced by 40%")
    assert "\\&" in _plain_to_tex_bullet("R&D team")


def test_rewrite_tex_no_changes(tmp_path):
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(SAMPLE_TEX, encoding="utf-8")

    report = rewrite_tex(tex_path, [])

    assert report.replacements == 0
    output = report.output_path.read_text(encoding="utf-8")
    assert output == SAMPLE_TEX


def test_rewrite_tex_replaces_bullet(tmp_path):
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(SAMPLE_TEX, encoding="utf-8")

    rewrites = [
        _rw(
            "Deployed on Docker with PostgreSQL.",
            "Deployed containerized services using Docker and PostgreSQL.",
        ),
    ]

    report = rewrite_tex(tex_path, rewrites)

    assert report.replacements == 1
    output = report.output_path.read_text(encoding="utf-8")
    assert "containerized services" in output
    assert "Education" in output


def test_rewrite_tex_preserves_other_sections(tmp_path):
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(SAMPLE_TEX, encoding="utf-8")

    rewrites = [
        _rw(
            "Built 12 FastAPI microservices, cut errors by 40%.",
            "Built microservices with FastAPI, reducing errors significantly.",
        ),
    ]

    report = rewrite_tex(tex_path, rewrites)

    output = report.output_path.read_text(encoding="utf-8")
    assert "VIT Chennai" in output
    assert "Education" in output


def test_rewrite_tex_section_filter(tmp_path):
    tex = SAMPLE_TEX.replace(
        r"\item Achieved \textbf{sub-2s} latency via SSE.",
        r"\item Achieved \textbf{sub-2s} latency via SSE.",
    )
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(tex, encoding="utf-8")

    rewrites = [
        _rw(
            "Deployed on Docker with PostgreSQL.",
            "Deployed containers.",
        ),
    ]

    report = rewrite_tex(tex_path, rewrites, section_filter="project")
    assert report.replacements == 1

    report2 = rewrite_tex(
        tex_path,
        rewrites,
        output_path=tmp_path / "edu.tex",
        section_filter="education",
    )
    assert report2.replacements == 0


def test_rewrite_tex_custom_output_path(tmp_path):
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(SAMPLE_TEX, encoding="utf-8")
    custom = tmp_path / "out" / "custom.tex"
    custom.parent.mkdir(parents=True)

    report = rewrite_tex(tex_path, [], output_path=custom)

    assert report.output_path == custom
    assert custom.exists()


def test_rewrite_tex_default_output_name(tmp_path):
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(SAMPLE_TEX, encoding="utf-8")

    report = rewrite_tex(tex_path, [])

    assert report.output_path.name == "resume_optimized.tex"


def test_rewrite_tex_multiple_replacements(tmp_path):
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(SAMPLE_TEX, encoding="utf-8")

    rewrites = [
        _rw(
            "Built 12 FastAPI microservices, cut errors by 40%.",
            "Built microservices with FastAPI.",
        ),
        _rw(
            "Deployed on Docker with PostgreSQL.",
            "Deployed using Docker and PostgreSQL.",
        ),
    ]

    report = rewrite_tex(tex_path, rewrites)
    assert report.replacements == 2

    output = report.output_path.read_text(encoding="utf-8")
    assert "Built microservices with FastAPI" in output
    assert "Deployed using Docker" in output
    assert "sub-2s" in output


def test_real_resume_rewrite(tmp_path):
    """Test rewriting against the actual resume.tex if it exists."""
    real = Path(__file__).resolve().parent.parent / "resume.tex"
    if not real.exists():
        return

    rewrites = [
        _rw(
            "Architected and deployed a full-stack AI wellness platform "
            "(React 18, TypeScript, FastAPI, PostgreSQL, pgvector) with "
            "multimodal journaling, semantic memory retrieval, AI-assisted "
            "wellness conversations, and personalised recovery-plan generation "
            "across 15+ interconnected product modules.",
            "Architected a full-stack AI wellness platform with React 18, "
            "TypeScript, FastAPI, and PostgreSQL, featuring multimodal "
            "journaling and AI-assisted conversations across 15+ modules.",
        ),
    ]

    rewrite_tex(
        real,
        rewrites,
        output_path=tmp_path / "resume_optimized.tex",
        section_filter="project",
    )

    output = (tmp_path / "resume_optimized.tex").read_text(encoding="utf-8")
    assert "Education" in output
    assert "Experience" in output
    assert "Skills" in output
