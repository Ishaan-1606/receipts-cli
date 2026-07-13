"""ATS keyword extraction fix — generic JD words no longer count as keywords."""

from __future__ import annotations

from receipts.ats.scorer import _keyword_match_score

JD = """
Software Engineer - Backend

We are looking for an experienced software engineer with strong skills in:
- Python, FastAPI, Docker, PostgreSQL
- Building REST APIs and microservices
- Strong communication and teamwork abilities
Requirements: bachelor degree in computer science, 2+ years experience.
"""


def test_generic_words_not_in_missing_list():
    # Resume that matches all the tech but none of the filler
    resume_text = "Python FastAPI Docker PostgreSQL REST microservices"
    result = _keyword_match_score(JD, resume_text)

    for generic in (
        "software",
        "engineer",
        "experience",
        "requirements",
        "skills",
        "strong",
        "degree",
    ):
        assert generic not in result.detail.lower().replace(
            "missing:", ""
        ), f"'{generic}' should not be treated as a keyword: {result.detail}"


def test_tech_terms_dominate_top_keywords():
    resume_text = "Python FastAPI Docker PostgreSQL REST microservices"
    result = _keyword_match_score(JD, resume_text)

    # With filler filtered and tech boosted, matching all tech terms
    # should produce a high score.
    assert result.score >= 50


def test_missing_tech_still_reported():
    resume_text = "Python FastAPI"  # no Docker, no PostgreSQL
    result = _keyword_match_score(JD, resume_text)

    assert "docker" in result.detail.lower() or "postgresql" in result.detail.lower()


def test_all_generic_jd_degrades_gracefully():
    generic_jd = (
        "Looking for a strong experienced team candidate with excellent skills."
    )
    result = _keyword_match_score(generic_jd, "Python developer resume")

    assert result.score == 50
    assert "No specific JD keywords" in result.detail
