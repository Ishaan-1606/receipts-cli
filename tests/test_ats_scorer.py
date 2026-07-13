"""Tests for receipts.ats.scorer — five-dimension ATS scoring engine."""

from __future__ import annotations

from receipts.ats.scorer import (
    ATSScore,
    BulletScore,
    _action_verb_score,
    _analyze_bullets,
    _keyword_match_score,
    _quantification_score,
    _tokenize,
    score_resume,
    score_tex_string,
)
from receipts.resume.tex_parser import parse_resume

SAMPLE_TEX = r"""
\begin{document}
\section{\textcolor{heading}{Projects}}
\begin{twocolentry}{\textcolor{subtle}{2025}}
    \textbf{My Project} \enspace{\small\textbar}\enspace Cool Thing
\end{twocolentry}
\begin{onecolentry}
    \begin{highlights}
        \item Architected 12 FastAPI microservices, reducing errors by 40\%.
        \item Deployed containerized services using Docker and PostgreSQL.
        \item Achieved sub-2s response latency via Server-Sent Events.
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Experience}}
\begin{twocolentry}{\textcolor{subtle}{2024}}
    \textbf{Software Engineer} \enspace{\small\textbar}\enspace Acme Corp
\end{twocolentry}
\begin{onecolentry}
    \begin{highlights}
        \item Led a team of 5 engineers to deliver the payment gateway in 3 months.
        \item Optimized database queries, improving throughput by 200\%.
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Education}}
\begin{twocolentry}{\textcolor{subtle}{2026}}
    \textbf{VIT Chennai} \enspace{\small\textbar}\enspace B.Tech CS
\end{twocolentry}
\section{\textcolor{heading}{Skills}}
\begin{onecolentry}
    \begin{highlights}
        \item Python, TypeScript, React, FastAPI, Docker, PostgreSQL, Redis
    \end{highlights}
\end{onecolentry}
\end{document}
"""

JD_TEXT = """
We are looking for a Software Engineer with experience in:
- Python, FastAPI, Docker, Kubernetes
- PostgreSQL and Redis
- Microservices architecture
- CI/CD pipelines
- React and TypeScript frontend development
- Strong communication and team leadership skills
"""


def test_tokenize_removes_stop_words():
    tokens = _tokenize("the quick brown fox jumps over the lazy dog")
    assert "the" not in tokens
    assert "over" not in tokens
    assert "quick" in tokens
    assert "brown" in tokens


def test_tokenize_handles_tech_terms():
    tokens = _tokenize("Python FastAPI c++ node.js")
    assert "python" in tokens
    assert "fastapi" in tokens
    assert "c++" in tokens
    assert "node.js" in tokens


def test_keyword_match_score_with_overlap():
    result = _keyword_match_score(
        JD_TEXT, "Python FastAPI Docker PostgreSQL React TypeScript"
    )
    assert result.name == "keyword_match"
    assert 0 <= result.score <= 100
    assert result.weight == 2.0


def test_keyword_match_score_no_jd():
    result = _keyword_match_score("", "Python FastAPI Docker")
    assert result.score == 50


def test_keyword_match_score_perfect():
    jd = "Python Docker"
    resume = "Python Docker and more Python Docker"
    result = _keyword_match_score(jd, resume)
    assert result.score >= 50


def test_action_verb_score_all_strong():
    bullets = [
        BulletScore("Architected system", "Projects", True, False, 2),
        BulletScore("Deployed services", "Projects", True, False, 2),
        BulletScore("Optimized queries", "Experience", True, True, 2),
    ]
    result = _action_verb_score(bullets)
    assert result.score == 100


def test_action_verb_score_none_strong():
    bullets = [
        BulletScore("Worked on features", "Projects", False, False, 3),
        BulletScore("Helped with testing", "Projects", False, False, 3),
    ]
    result = _action_verb_score(bullets)
    assert result.score == 0


def test_action_verb_score_empty():
    result = _action_verb_score([])
    assert result.score == 0


def test_quantification_score_all_quantified():
    bullets = [
        BulletScore("Reduced latency by 40%", "Projects", True, True, 5),
        BulletScore("Led 5 engineers", "Experience", True, True, 3),
    ]
    result = _quantification_score(bullets)
    assert result.score >= 90


def test_quantification_score_none():
    bullets = [
        BulletScore("Built services", "Projects", True, False, 2),
        BulletScore("Deployed code", "Projects", True, False, 2),
    ]
    result = _quantification_score(bullets)
    assert result.score == 0


def test_analyze_bullets_from_resume():
    resume = parse_resume(SAMPLE_TEX)
    bullets = _analyze_bullets(resume)
    assert len(bullets) == 6

    first = bullets[0]
    assert first.has_action_verb is True  # "Architected"
    assert first.has_number is True  # "12" and "40%"
    assert first.word_count > 3


def test_score_resume_produces_five_dimensions():
    resume = parse_resume(SAMPLE_TEX)
    result = score_resume(resume, JD_TEXT)

    assert isinstance(result, ATSScore)
    assert len(result.dimensions) == 5
    assert 0 <= result.composite <= 100


def test_score_resume_dimension_names():
    resume = parse_resume(SAMPLE_TEX)
    result = score_resume(resume, JD_TEXT)

    names = {d.name for d in result.dimensions}
    assert names == {
        "keyword_match",
        "action_verbs",
        "quantification",
        "section_completeness",
        "brevity",
    }


def test_score_resume_completeness_with_all_sections():
    resume = parse_resume(SAMPLE_TEX)
    result = score_resume(resume, JD_TEXT)

    completeness = result.dimension("section_completeness")
    assert completeness is not None
    assert completeness.score >= 80  # has all 4 core sections


def test_score_tex_string():
    result = score_tex_string(SAMPLE_TEX, JD_TEXT)
    assert isinstance(result, ATSScore)
    assert result.composite > 0


def test_dimension_lookup():
    resume = parse_resume(SAMPLE_TEX)
    result = score_resume(resume, JD_TEXT)

    assert result.dimension("keyword_match") is not None
    assert result.dimension("nonexistent") is None


def test_keyword_score_detects_missing_keywords():
    resume = parse_resume(SAMPLE_TEX)
    result = score_resume(resume, JD_TEXT)

    kw = result.dimension("keyword_match")
    assert kw is not None
    # "kubernetes" and "ci/cd" are in JD but not in the resume
    assert "Missing" in kw.detail or kw.score < 100


def test_brevity_score_reasonable():
    resume = parse_resume(SAMPLE_TEX)
    result = score_resume(resume, JD_TEXT)

    brevity = result.dimension("brevity")
    assert brevity is not None
    assert brevity.score > 50  # our bullets are reasonably sized


def test_composite_is_weighted_average():
    resume = parse_resume(SAMPLE_TEX)
    result = score_resume(resume, JD_TEXT)

    total_weight = sum(d.weight for d in result.dimensions)
    expected = sum(d.score * d.weight for d in result.dimensions) / total_weight
    assert abs(result.composite - round(expected, 1)) < 0.2
