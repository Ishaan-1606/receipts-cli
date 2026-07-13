"""LaTeX resume parser tests — run against inline snippets and the real resume."""

from __future__ import annotations

from pathlib import Path

from receipts.resume.tex_parser import (
    clean_tex,
    parse_file,
    parse_resume,
)

RESUME_PATH = Path(__file__).resolve().parent.parent / "resume.tex"


# --- clean_tex ---------------------------------------------------------


def test_clean_strips_textbf_and_textit() -> None:
    assert clean_tex(r"\textbf{hello} \textit{world}") == "hello world"


def test_clean_strips_textcolor() -> None:
    assert clean_tex(r"\textcolor{accent}{HELLO}") == "HELLO"


def test_clean_nested_commands() -> None:
    raw = r"\textbf{\textcolor{accent}{NAME}}"
    assert clean_tex(raw) == "NAME"


def test_clean_preserves_tilde_sim() -> None:
    assert "~40%" in clean_tex(r"\textbf{\(\sim\)40\%}")


def test_clean_spacing_commands() -> None:
    raw = r"a\enspace b\,c~d"
    cleaned = clean_tex(raw)
    assert "a" in cleaned and "b" in cleaned
    assert "~" not in cleaned  # ~ converted to space


def test_clean_href_keeps_link_text() -> None:
    raw = r"\href{https://example.com}{My Site}"
    assert clean_tex(raw) == "My Site"


def test_clean_escaped_chars() -> None:
    assert "%" in clean_tex(r"100\%")
    assert "_" in clean_tex(r"my\_var")
    assert "&" in clean_tex(r"A \& B")


def test_clean_en_dash() -> None:
    assert "–" in clean_tex("Jan 2026 -- May 2026")


# --- parse_resume (inline) --------------------------------------------

MINI_TEX = r"""
\begin{document}
\begin{header}
{\fontsize{24pt}{24pt}\selectfont\textbf{\textcolor{accent}{TEST NAME}}}
\end{header}
\section{\textcolor{heading}{Experience}}
\begin{twocolentry}{
    \textcolor{subtle}{Jan 2025 -- Jun 2025}
}
    \textbf{Engineer} \enspace{\small\textbar}\enspace Acme Corp
\end{twocolentry}
\begin{onecolentry}
    \begin{highlights}
        \item Built a thing with \textbf{FastAPI} and \textbf{PostgreSQL}.
        \item Reduced latency by \textbf{\(\sim\)40\%}.
    \end{highlights}
\end{onecolentry}
\section{\textcolor{heading}{Skills}}
\begin{onecolentry}
    \textbf{Languages:} Python, JavaScript
\end{onecolentry}
\end{document}
"""


def test_parse_extracts_name() -> None:
    resume = parse_resume(MINI_TEX)
    assert resume.name == "TEST NAME"


def test_parse_finds_sections() -> None:
    resume = parse_resume(MINI_TEX)
    names = [s.name for s in resume.sections]
    assert "Experience" in names
    assert "Skills" in names


def test_parse_experience_entry() -> None:
    resume = parse_resume(MINI_TEX)
    exp = next(s for s in resume.sections if s.name == "Experience")
    assert len(exp.entries) == 1
    entry = exp.entries[0]
    assert "Engineer" in entry.heading
    assert "Acme Corp" in entry.heading
    assert "2025" in entry.date
    assert len(entry.bullets) == 2
    assert "FastAPI" in entry.bullets[0].text
    assert "~40%" in entry.bullets[1].text


def test_parse_skills_entries() -> None:
    resume = parse_resume(MINI_TEX)
    skills = next(s for s in resume.sections if s.name == "Skills")
    assert len(skills.entries) == 1
    assert "Python" in skills.entries[0].heading


def test_all_bullets_property() -> None:
    resume = parse_resume(MINI_TEX)
    bullets = resume.all_bullets
    assert len(bullets) == 2
    assert all(sec == "Experience" for sec, _, _ in bullets)


# --- parse_file against the real resume --------------------------------


def test_parse_real_resume_sections() -> None:
    if not RESUME_PATH.exists():
        return  # skip if resume.tex not present
    resume = parse_file(RESUME_PATH)
    names = {s.name for s in resume.sections}
    assert "Experience" in names
    assert "Projects" in names
    assert "Education" in names
    assert "Skills" in names


def test_parse_real_resume_name() -> None:
    if not RESUME_PATH.exists():
        return
    resume = parse_file(RESUME_PATH)
    assert "ISHAAN" in resume.name.upper()


def test_parse_real_resume_experience_bullets() -> None:
    if not RESUME_PATH.exists():
        return
    resume = parse_file(RESUME_PATH)
    exp = next(s for s in resume.sections if s.name == "Experience")
    ey = exp.entries[0]
    assert "Intern" in ey.heading or "EY" in ey.heading or "Ernst" in ey.heading
    assert len(ey.bullets) >= 3


def test_parse_real_resume_publication_body() -> None:
    if not RESUME_PATH.exists():
        return
    resume = parse_file(RESUME_PATH)
    pub = next((s for s in resume.sections if s.name == "Publication"), None)
    if pub is None:
        return
    assert len(pub.entries) >= 1
    entry = pub.entries[0]
    has_content = entry.bullets or "Benchmarked" in entry.heading
    assert has_content
