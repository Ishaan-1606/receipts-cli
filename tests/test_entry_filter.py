"""Entry-scoped claim extraction — verify only the project you ingested."""

from __future__ import annotations

from receipts.resume.claim_extractor import extract_claims
from receipts.resume.tex_parser import parse_resume

MULTI_ENTRY_TEX = r"""
\begin{document}
\section{\textcolor{heading}{Projects}}
\begin{twocolentry}{\textcolor{subtle}{2026}}
    \textbf{One More Light} \enspace{\small\textbar}\enspace AI wellness platform
\end{twocolentry}
\begin{onecolentry}
    \begin{highlights}
        \item Architected 15 FastAPI routes with PostgreSQL and pgvector.
    \end{highlights}
\end{onecolentry}
\begin{twocolentry}{\textcolor{subtle}{2026}}
    \textbf{Receipts CLI} \enspace{\small\textbar}\enspace Resume verifier
\end{twocolentry}
\begin{onecolentry}
    \begin{highlights}
        \item Built a ChromaDB knowledge base over 300 code artifacts.
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Experience}}
\begin{twocolentry}{\textcolor{subtle}{2025}}
    \textbf{Acme Corp} \enspace{\small\textbar}\enspace SWE Intern
\end{twocolentry}
\begin{onecolentry}
    \begin{highlights}
        \item Reduced API latency by 40\% using Redis caching.
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Technical Skills}}
\begin{onecolentry}
    \begin{highlights}
        \item Python, TypeScript, Docker, PostgreSQL
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Education}}
\begin{twocolentry}{\textcolor{subtle}{2026}}
    \textbf{VIT Chennai} \enspace{\small\textbar}\enspace B.Tech CS
\end{twocolentry}
\end{document}
"""


def _resume():
    return parse_resume(MULTI_ENTRY_TEX)


def test_no_entry_filter_extracts_everything():
    claims = extract_claims(_resume())
    headings = {c.entry_heading for c in claims}
    assert any("One More Light" in h for h in headings)
    assert any("Receipts CLI" in h for h in headings)
    assert any("Acme Corp" in h for h in headings)


def test_entry_filter_scopes_to_one_project():
    claims = extract_claims(_resume(), entries=["one more light"])

    non_skills = [c for c in claims if c.section_type != "skills"]
    assert non_skills, "expected claims from the matched entry"
    assert all("One More Light" in c.entry_heading for c in non_skills)
    # The other project and experience must be gone
    assert not any("Receipts CLI" in c.entry_heading for c in claims)
    assert not any("Acme Corp" in c.entry_heading for c in claims)


def test_entry_filter_keeps_skills_by_default():
    claims = extract_claims(_resume(), entries=["one more light"])
    skills = [c for c in claims if c.section_type == "skills"]
    assert skills, "skills section should stay included for JD matching"


def test_entry_filter_can_drop_skills():
    claims = extract_claims(
        _resume(), entries=["one more light"], include_skills_with_entries=False
    )
    assert not any(c.section_type == "skills" for c in claims)


def test_entry_filter_excludes_education():
    claims = extract_claims(_resume(), entries=["one more light"])
    assert not any(c.section_type == "education" for c in claims)


def test_entry_filter_case_insensitive_substring():
    claims = extract_claims(_resume(), entries=["RECEIPTS"])
    non_skills = [c for c in claims if c.section_type != "skills"]
    assert non_skills
    assert all("Receipts CLI" in c.entry_heading for c in non_skills)


def test_entry_filter_multiple_entries():
    claims = extract_claims(_resume(), entries=["one more light", "acme"])
    headings = {c.entry_heading for c in claims if c.section_type != "skills"}
    assert any("One More Light" in h for h in headings)
    assert any("Acme Corp" in h for h in headings)
    assert not any("Receipts CLI" in h for h in headings)


def test_entry_filter_no_match_leaves_only_skills():
    claims = extract_claims(_resume(), entries=["nonexistent project"])
    assert claims, "skills should still be present"
    assert all(c.section_type == "skills" for c in claims)


def test_entry_and_section_filters_combine():
    claims = extract_claims(_resume(), sections=["project"], entries=["one more light"])
    # Section filter removes skills before the entry filter's skills pass
    assert claims
    assert all("One More Light" in c.entry_heading for c in claims)
