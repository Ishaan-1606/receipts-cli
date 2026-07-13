"""Tests for receipts.ats.stats — statistical confidence intervals."""

from __future__ import annotations

from receipts.ats.scorer import BulletScore, score_tex_string
from receipts.ats.stats import (
    ConfidenceInterval,
    ImprovementReport,
    _bootstrap_ci,
    _bullet_metric_deltas,
    compute_improvement,
)

ORIGINAL_TEX = r"""
\begin{document}
\section{\textcolor{heading}{Projects}}
\begin{onecolentry}
    \begin{highlights}
        \item Worked on features for the app.
        \item Helped with testing the services.
        \item Used Python for development.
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
\begin{onecolentry}
    \begin{highlights}
        \item Architected 12 FastAPI microservices, reducing errors by 40\%.
        \item Deployed containerized services using Docker on AWS.
        \item Built CI/CD pipelines cutting deploy time by 60\%.
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Education}}
\begin{twocolentry}{\textcolor{subtle}{2026}}
    \textbf{VIT Chennai}
\end{twocolentry}
\end{document}
"""

JD = "Python FastAPI Docker microservices CI/CD AWS"


def test_bootstrap_ci_basic():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    ci = _bootstrap_ci(values, confidence=0.95, n_bootstrap=500)

    assert isinstance(ci, ConfidenceInterval)
    assert ci.mean == 3.0
    assert ci.lower <= ci.mean <= ci.upper
    assert ci.confidence == 0.95
    assert ci.n_samples == 5


def test_bootstrap_ci_all_same():
    values = [5.0, 5.0, 5.0, 5.0]
    ci = _bootstrap_ci(values, n_bootstrap=100)

    assert ci.mean == 5.0
    assert ci.lower == 5.0
    assert ci.upper == 5.0


def test_bootstrap_ci_empty():
    ci = _bootstrap_ci([])

    assert ci.mean == 0.0
    assert ci.n_samples == 0


def test_bootstrap_ci_single_value():
    ci = _bootstrap_ci([3.5])

    assert ci.mean == 3.5
    assert ci.n_samples == 1


def test_bullet_metric_deltas_paired():
    before = [
        BulletScore("Worked on app", "Projects", False, False, 4),
        BulletScore("Helped with testing", "Projects", False, False, 3),
    ]
    after = [
        BulletScore("Architected system", "Projects", True, True, 2),
        BulletScore("Deployed services", "Projects", True, False, 2),
    ]

    deltas = _bullet_metric_deltas(before, after)

    assert deltas["action_verbs"] == [1.0, 1.0]
    assert deltas["quantification"] == [1.0, 0.0]


def test_bullet_metric_deltas_more_after():
    before = [
        BulletScore("Worked on app", "Projects", False, False, 4),
    ]
    after = [
        BulletScore("Architected system", "Projects", True, True, 2),
        BulletScore("Built pipeline", "Projects", True, True, 2),
    ]

    deltas = _bullet_metric_deltas(before, after)

    # First is paired delta, second is just the after value
    assert deltas["action_verbs"] == [1.0, 1.0]
    assert deltas["quantification"] == [1.0, 1.0]


def test_compute_improvement_detects_improvement():
    before = score_tex_string(ORIGINAL_TEX, JD)
    after = score_tex_string(IMPROVED_TEX, JD)

    report = compute_improvement(before, after)

    assert isinstance(report, ImprovementReport)
    assert report.composite_delta > 0
    assert report.n_bullets_before == 3
    assert report.n_bullets_after == 3


def test_compute_improvement_no_change():
    before = score_tex_string(ORIGINAL_TEX, JD)

    report = compute_improvement(before, before)

    assert report.composite_delta == 0.0
    assert report.significant is False


def test_compute_improvement_summary():
    before = score_tex_string(ORIGINAL_TEX, JD)
    after = score_tex_string(IMPROVED_TEX, JD)

    report = compute_improvement(before, after)
    summary = report.summary

    assert "Composite improvement:" in summary
    assert "Bullets:" in summary
    assert "Statistically significant:" in summary


def test_compute_improvement_verb_ci():
    before = score_tex_string(ORIGINAL_TEX, JD)
    after = score_tex_string(IMPROVED_TEX, JD)

    report = compute_improvement(before, after)

    if report.action_verbs_ci:
        assert report.action_verbs_ci.mean >= 0
        assert report.action_verbs_ci.lower <= report.action_verbs_ci.upper
