"""Identity-based TeX replacement — exact raw-TeX matching, fuzzy fallback."""

from __future__ import annotations

from receipts.rewrite.tex_rewriter import rewrite_tex
from receipts.verify.rewriter import RewriteResult

# A resume where skills rows are onecolentry lines with NO \item —
# exactly the shape the fuzzy matcher used to skip.
TEX = r"""
\begin{document}
\section{\textcolor{heading}{Projects}}
\begin{onecolentry}
    \begin{highlights}
        \item Built \textbf{12 FastAPI} microservices, cut errors by \textbf{40\%}.
        \item Deployed on \textbf{Docker} with \textbf{PostgreSQL}.
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Technical Skills}}
\begin{onecolentry}
    \textbf{Languages:} Python, SQL, Java, Kotlin
\end{onecolentry}
\begin{onecolentry}
    \textbf{Backend:} FastAPI, Flask, Express.js
\end{onecolentry}
\section{\textcolor{heading}{Education}}
\begin{twocolentry}{\textcolor{subtle}{2026}}
    \textbf{VIT Chennai}
\end{twocolentry}
\end{document}
"""


def _rw(original: str, rewritten: str, raw: str = "") -> RewriteResult:
    return RewriteResult(
        original=original,
        rewritten=rewritten,
        explanation="t",
        original_raw=raw,
    )


def test_identity_replaces_onecolentry_skills_row(tmp_path):
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(TEX, encoding="utf-8")

    rewrites = [
        _rw(
            "Languages: Python, SQL, Java, Kotlin",
            "Languages: Python, SQL, TypeScript",
            raw=r"\textbf{Languages:} Python, SQL, Java, Kotlin",
        ),
    ]

    report = rewrite_tex(tex_path, rewrites)

    assert report.replacements == 1
    assert report.skipped == 0
    out = report.output_path.read_text(encoding="utf-8")
    assert "Languages: Python, SQL, TypeScript" in out
    assert "Java, Kotlin" not in out
    # Everything else untouched
    assert r"\textbf{Backend:} FastAPI, Flask, Express.js" in out
    assert "VIT Chennai" in out


def test_identity_replaces_item_by_raw(tmp_path):
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(TEX, encoding="utf-8")

    rewrites = [
        _rw(
            "Deployed on Docker with PostgreSQL.",
            "Deployed containerized services with Docker and PostgreSQL.",
            raw=r"Deployed on \textbf{Docker} with \textbf{PostgreSQL}.",
        ),
    ]

    report = rewrite_tex(tex_path, rewrites)

    assert report.replacements == 1
    out = report.output_path.read_text(encoding="utf-8")
    assert "containerized services" in out
    # The \item marker before the replaced content must survive
    assert out.count("\\item") == 2


def test_fuzzy_fallback_still_works_without_raw(tmp_path):
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(TEX, encoding="utf-8")

    rewrites = [
        _rw(
            "Deployed on Docker with PostgreSQL.",
            "Deployed using Docker.",
            raw="",  # no identity — must fall back to fuzzy matching
        ),
    ]

    report = rewrite_tex(tex_path, rewrites)

    assert report.replacements == 1
    assert "Deployed using Docker." in report.output_path.read_text(encoding="utf-8")


def test_ambiguous_raw_falls_back_instead_of_guessing(tmp_path):
    # Duplicate raw text appears twice — identity must NOT pick one blindly.
    tex = TEX.replace(
        r"\textbf{Backend:} FastAPI, Flask, Express.js",
        r"\textbf{Languages:} Python, SQL, Java, Kotlin",
    )
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(tex, encoding="utf-8")

    rewrites = [
        _rw(
            "Languages: Python, SQL, Java, Kotlin",
            "Languages: Python only",
            raw=r"\textbf{Languages:} Python, SQL, Java, Kotlin",
        ),
    ]

    report = rewrite_tex(tex_path, rewrites)

    # Ambiguous identity is skipped; there are no \item spans matching it
    # either, so it's honestly reported as skipped, not silently guessed.
    assert report.replacements == 0
    assert report.skipped == 1


def test_both_passes_together(tmp_path):
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(TEX, encoding="utf-8")

    rewrites = [
        _rw(
            "Languages: Python, SQL, Java, Kotlin",
            "Languages: Python, SQL",
            raw=r"\textbf{Languages:} Python, SQL, Java, Kotlin",
        ),
        _rw(
            "Built 12 FastAPI microservices, cut errors by 40%.",
            "Built 12 FastAPI microservices with tested reliability.",
            raw="",  # fuzzy path
        ),
    ]

    report = rewrite_tex(tex_path, rewrites)

    assert report.replacements == 2
    assert report.skipped == 0
    out = report.output_path.read_text(encoding="utf-8")
    assert "Languages: Python, SQL" in out
    assert "tested reliability" in out


def test_parser_preserves_raw_for_standalone_onecolentry():
    """Skills rows parsed as heading-only entries must keep their raw TeX."""
    from receipts.resume.tex_parser import parse_resume

    resume = parse_resume(TEX)
    skills_items = [
        (sec, heading, bullet)
        for sec, heading, bullet in resume.all_items
        if "Skills" in sec
    ]

    assert skills_items, "skills rows should appear in all_items"
    for _sec, _heading, bullet in skills_items:
        # The raw must be the literal source text, not the cleaned version.
        assert bullet.raw_tex in TEX, f"raw not verbatim: {bullet.raw_tex!r}"


def test_end_to_end_claims_carry_real_raw():
    """Claims from skills rows carry raw TeX that identity-replaces."""
    from receipts.resume.claim_extractor import extract_claims
    from receipts.resume.tex_parser import parse_resume

    resume = parse_resume(TEX)
    claims = extract_claims(resume)
    skills_claims = [c for c in claims if "Skills" in c.section]

    assert skills_claims
    for c in skills_claims:
        assert c.bullet_raw in TEX


def test_identity_respects_section_filter(tmp_path):
    tex_path = tmp_path / "resume.tex"
    tex_path.write_text(TEX, encoding="utf-8")

    rewrites = [
        _rw(
            "Languages: Python, SQL, Java, Kotlin",
            "Languages: changed",
            raw=r"\textbf{Languages:} Python, SQL, Java, Kotlin",
        ),
    ]

    # Filter to Projects only — the skills row must NOT be touched.
    report = rewrite_tex(
        tex_path,
        rewrites,
        output_path=tmp_path / "out.tex",
        section_filter="project",
    )

    assert report.replacements == 0
    assert "Java, Kotlin" in (tmp_path / "out.tex").read_text(encoding="utf-8")
