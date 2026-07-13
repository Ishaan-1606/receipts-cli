"""Tests for receipts.ats.comparator — before/after ATS comparison."""

from __future__ import annotations

from receipts.ats.comparator import (
    ComparisonReport,
    DimensionDelta,
    compare_scores,
    compare_tex_strings,
)
from receipts.ats.scorer import score_tex_string

ORIGINAL_TEX = r"""
\begin{document}
\section{\textcolor{heading}{Projects}}
\begin{twocolentry}{\textcolor{subtle}{2025}}
    \textbf{My Project}
\end{twocolentry}
\begin{onecolentry}
    \begin{highlights}
        \item Worked on various features for the application.
        \item Helped with testing and deployment of services.
        \item Used Python and Docker for development.
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Education}}
\begin{twocolentry}{\textcolor{subtle}{2026}}
    \textbf{VIT Chennai}
\end{twocolentry}
\end{document}
"""

IMPROVED_TEX = r"""
\begin{document}
\section{\textcolor{heading}{Projects}}
\begin{twocolentry}{\textcolor{subtle}{2025}}
    \textbf{My Project}
\end{twocolentry}
\begin{onecolentry}
    \begin{highlights}
        \item Architected 12 microservices using FastAPI, reducing errors by 40\%.
        \item Deployed containerized services with Docker and PostgreSQL on AWS.
        \item Built CI/CD pipelines with GitHub Actions, cutting deploy time by 60\%.
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Education}}
\begin{twocolentry}{\textcolor{subtle}{2026}}
    \textbf{VIT Chennai}
\end{twocolentry}
\end{document}
"""

JD_TEXT = """
Looking for experience with Python, FastAPI, Docker, PostgreSQL,
microservices, CI/CD, AWS, and GitHub Actions.
"""


def test_compare_scores_basic():
    before = score_tex_string(ORIGINAL_TEX, JD_TEXT)
    after = score_tex_string(IMPROVED_TEX, JD_TEXT)

    report = compare_scores(before, after)

    assert isinstance(report, ComparisonReport)
    assert len(report.deltas) == 5


def test_improved_resume_scores_higher():
    before = score_tex_string(ORIGINAL_TEX, JD_TEXT)
    after = score_tex_string(IMPROVED_TEX, JD_TEXT)

    report = compare_scores(before, after)

    # The improved version has strong verbs, numbers, and JD keywords
    assert report.composite_delta > 0
    assert report.improved is True


def test_compare_tex_strings():
    report = compare_tex_strings(ORIGINAL_TEX, IMPROVED_TEX, JD_TEXT)

    assert isinstance(report, ComparisonReport)
    assert report.improved is True


def test_dimension_deltas_have_correct_fields():
    report = compare_tex_strings(ORIGINAL_TEX, IMPROVED_TEX, JD_TEXT)

    for delta in report.deltas:
        assert isinstance(delta, DimensionDelta)
        assert 0 <= delta.before <= 100
        assert 0 <= delta.after <= 100
        assert delta.delta == delta.after - delta.before


def test_action_verb_dimension_improves():
    report = compare_tex_strings(ORIGINAL_TEX, IMPROVED_TEX, JD_TEXT)

    verb_delta = next(d for d in report.deltas if d.name == "action_verbs")
    # "Worked" and "Helped" are weak, "Architected/Deployed/Built" are strong
    assert verb_delta.delta > 0


def test_quantification_dimension_improves():
    report = compare_tex_strings(ORIGINAL_TEX, IMPROVED_TEX, JD_TEXT)

    quant_delta = next(d for d in report.deltas if d.name == "quantification")
    # Original has no numbers, improved has "12", "40%", "60%"
    assert quant_delta.delta > 0


def test_summary_format():
    report = compare_tex_strings(ORIGINAL_TEX, IMPROVED_TEX, JD_TEXT)

    summary = report.summary
    assert "Composite:" in summary
    assert "→" in summary


def test_same_resume_zero_delta():
    report = compare_tex_strings(ORIGINAL_TEX, ORIGINAL_TEX, JD_TEXT)

    assert report.composite_delta == 0.0
    assert report.improved is False
    for delta in report.deltas:
        assert delta.delta == 0
