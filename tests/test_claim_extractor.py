"""Claim extractor tests — numeric, technology, and contextual claims."""

from __future__ import annotations

from pathlib import Path

from receipts.resume.claim_extractor import (
    Claim,
    classify_section,
    extract_claims,
)
from receipts.resume.tex_parser import parse_file, parse_resume

RESUME_PATH = Path(__file__).resolve().parent.parent / "resume.tex"


def _values(claims: list[Claim], claim_type: str) -> list[str]:
    return [c.value for c in claims if c.claim_type == claim_type]


MINI_TEX = r"""
\begin{document}
\begin{header}
{\textbf{\textcolor{accent}{TEST}}}
\end{header}
\section{\textcolor{heading}{Experience}}
\begin{twocolentry}{\textcolor{subtle}{2025}}
    \textbf{Engineer} \enspace{\small\textbar}\enspace Acme
\end{twocolentry}
\begin{onecolentry}
    \begin{highlights}
        \item Built \textbf{12 FastAPI} microservices, cut errors \textbf{\(\sim\)40\%}.
        \item Achieved \textbf{sub-2s} first-token latency via \textbf{React} and SSE.
        \item Deployed on \textbf{Docker} with \textbf{PostgreSQL} and \textbf{Nginx}.
    \end{highlights}
\end{onecolentry}
\end{document}
"""


def test_extracts_percentages() -> None:
    resume = parse_resume(MINI_TEX)
    claims = extract_claims(resume)
    nums = _values(claims, "numeric")
    assert any("40%" in v for v in nums)


def test_extracts_counts() -> None:
    resume = parse_resume(MINI_TEX)
    claims = extract_claims(resume)
    nums = _values(claims, "numeric")
    assert any("12" in v for v in nums)


def test_extracts_latency() -> None:
    resume = parse_resume(MINI_TEX)
    claims = extract_claims(resume)
    nums = _values(claims, "numeric")
    assert any("sub-2s" in v for v in nums)


def test_extracts_technology_names() -> None:
    resume = parse_resume(MINI_TEX)
    claims = extract_claims(resume)
    techs = _values(claims, "technology")
    assert "FastAPI" in techs
    assert "Docker" in techs
    assert "PostgreSQL" in techs
    assert "Nginx" in techs


def test_multi_word_tech() -> None:
    resume = parse_resume(MINI_TEX)
    claims = extract_claims(resume)
    techs = _values(claims, "technology")
    assert "React" in techs
    assert "SSE" in techs


def test_no_duplicate_tech_per_bullet() -> None:
    resume = parse_resume(MINI_TEX)
    claims = extract_claims(resume)
    for bullet_text in {c.bullet_text for c in claims}:
        bullet_claims = [
            c
            for c in claims
            if c.bullet_text == bullet_text and c.claim_type == "technology"
        ]
        tech_values = [c.value for c in bullet_claims]
        assert len(tech_values) == len(set(tech_values))


def test_claims_have_snippets() -> None:
    resume = parse_resume(MINI_TEX)
    claims = extract_claims(resume)
    assert all(c.snippet for c in claims)


def test_claims_reference_correct_section() -> None:
    resume = parse_resume(MINI_TEX)
    claims = extract_claims(resume)
    assert all(c.section == "Experience" for c in claims)


# --- Real resume -------------------------------------------------------


def test_real_resume_has_numeric_claims() -> None:
    if not RESUME_PATH.exists():
        return
    resume = parse_file(RESUME_PATH)
    claims = extract_claims(resume)
    nums = [c for c in claims if c.claim_type == "numeric"]
    assert len(nums) >= 10


def test_real_resume_has_tech_claims() -> None:
    if not RESUME_PATH.exists():
        return
    resume = parse_file(RESUME_PATH)
    claims = extract_claims(resume)
    techs = _values(claims, "technology")
    assert "FastAPI" in techs
    assert "Snowflake" in techs or "ChromaDB" in techs


# --- Phase 8: section classification -----------------------------------


def test_classify_section_project() -> None:
    assert classify_section("Projects") == "project"
    assert classify_section("Personal Projects") == "project"


def test_classify_section_experience() -> None:
    assert classify_section("Experience") == "experience"
    assert classify_section("Work Experience") == "experience"
    assert classify_section("Internship") == "experience"


def test_classify_section_education() -> None:
    assert classify_section("Education") == "education"


def test_classify_section_skills() -> None:
    assert classify_section("Skills") == "skills"
    assert classify_section("Technical Skills") == "skills"


def test_classify_section_other() -> None:
    assert classify_section("Certifications") == "other"
    assert classify_section("Publication") == "other"
    assert classify_section("Awards") == "other"
    assert classify_section("Extracurriculars") == "other"
    assert classify_section("Random Heading") == "other"


def test_experience_claims_have_section_type() -> None:
    resume = parse_resume(MINI_TEX)
    claims = extract_claims(resume)
    assert all(c.section_type == "experience" for c in claims)


MULTI_SECTION_TEX = r"""
\begin{document}
\begin{header}
{\textbf{\textcolor{accent}{TEST}}}
\end{header}
\section{\textcolor{heading}{Education}}
\begin{twocolentry}{\textcolor{subtle}{2026}}
    \textbf{VIT Chennai} \enspace{\small\textbar}\enspace B.Tech CS \enspace{\small\textbar}\enspace CGPA: 9.11
\end{twocolentry}
\section{\textcolor{heading}{Experience}}
\begin{twocolentry}{\textcolor{subtle}{2025}}
    \textbf{Engineer} \enspace{\small\textbar}\enspace Acme
\end{twocolentry}
\begin{onecolentry}
    \begin{highlights}
        \item Led cross-functional collaboration to deliver a product on time.
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Skills}}
\begin{onecolentry}
    \textbf{Languages:} Python, TypeScript, Java
\end{onecolentry}
\section{\textcolor{heading}{Certifications}}
\begin{onecolentry}
    \textbf{GitHub Copilot Certification} \enspace{\small\textbar}\enspace Microsoft
\end{onecolentry}
\end{document}
"""


def test_contextual_claims_for_experience() -> None:
    resume = parse_resume(MULTI_SECTION_TEX)
    claims = extract_claims(resume, sections=["experience"])
    contextual = [c for c in claims if c.claim_type == "contextual"]
    assert len(contextual) >= 1
    assert all(c.section_type == "experience" for c in contextual)


def test_contextual_claims_for_certifications() -> None:
    resume = parse_resume(MULTI_SECTION_TEX)
    claims = extract_claims(resume, sections=["certification"])
    assert len(claims) >= 1
    assert all(c.section_type == "other" for c in claims)


def test_skills_section_extracts_tech() -> None:
    resume = parse_resume(MULTI_SECTION_TEX)
    claims = extract_claims(resume, sections=["skill"])
    techs = _values(claims, "technology")
    assert "Python" in techs
    assert "TypeScript" in techs


def test_all_sections_produce_claims() -> None:
    """Every section in the multi-section resume produces at least one claim."""
    resume = parse_resume(MULTI_SECTION_TEX)
    claims = extract_claims(resume)
    sections_with_claims = {c.section for c in claims}
    assert "Experience" in sections_with_claims
    assert "Skills" in sections_with_claims
    assert "Certifications" in sections_with_claims
