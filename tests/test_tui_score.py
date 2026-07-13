"""Tests for receipts.tui.score_app — ATS scoring TUI."""

from __future__ import annotations

import pytest

from receipts.tui.score_app import ScoreApp

SAMPLE_TEX = r"""
\begin{document}
\section{\textcolor{heading}{Projects}}
\begin{onecolentry}
    \begin{highlights}
        \item Architected 12 FastAPI microservices, reducing errors by 40\%.
        \item Deployed containerized services using Docker and PostgreSQL.
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Education}}
\begin{twocolentry}{\textcolor{subtle}{2026}}
    \textbf{VIT Chennai}
\end{twocolentry}
\end{document}
"""

JD_TEXT = "Python FastAPI Docker PostgreSQL microservices"


@pytest.fixture()
def tex_and_jd(tmp_path):
    tex = tmp_path / "resume.tex"
    tex.write_text(SAMPLE_TEX, encoding="utf-8")
    jd = tmp_path / "jd.txt"
    jd.write_text(JD_TEXT, encoding="utf-8")
    return tex, jd


def test_score_app_instantiates(tex_and_jd):
    tex, jd = tex_and_jd
    app = ScoreApp(tex, jd)
    assert app.resume_path == tex
    assert app.jd_path == jd
    assert app.compare_path is None
    assert app.show_stats is False


def test_score_app_with_compare(tex_and_jd, tmp_path):
    tex, jd = tex_and_jd
    compare = tmp_path / "optimized.tex"
    compare.write_text(SAMPLE_TEX, encoding="utf-8")

    app = ScoreApp(tex, jd, compare_path=compare, show_stats=True)
    assert app.compare_path == compare
    assert app.show_stats is True


def test_score_app_has_bindings(tex_and_jd):
    tex, jd = tex_and_jd
    app = ScoreApp(tex, jd)

    binding_keys = [b[0] for b in app.BINDINGS]
    assert "q" in binding_keys
    assert "s" in binding_keys
    assert "b" in binding_keys
    assert "l" in binding_keys
