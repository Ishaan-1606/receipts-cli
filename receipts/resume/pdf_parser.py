"""Parse a PDF (or plain-text) resume into the tex_parser structures.

Friction killer: most people's resume is a PDF, not a LaTeX source. A PDF
is flat text with no macros to anchor on, so this parser rebuilds the
structure with layout heuristics — section keywords, bullet glyphs, wrap
continuation, heading/date shapes. It emits the exact same ``ParsedResume``
shapes as ``tex_parser``, so everything downstream (claim extraction,
verification, AMA, dossier) is untouched.

Costs ZERO LLM calls — text extraction is pypdf, structure is regex and
rules. Honest limits: text-layer PDFs parse well; unusual layouts may
mis-group a line or two; scanned/image PDFs have no text at all and are
rejected with a clear message instead of guessed at.
"""

from __future__ import annotations

import re
from pathlib import Path

from receipts.errors import ReceiptsError
from receipts.resume.tex_parser import (
    ParsedResume,
    ResumeBullet,
    ResumeEntry,
    ResumeSection,
)

#: Canonical section keywords (lowercase). A short line that normalizes to
#: one of these — or is ALL CAPS and contains one — starts a new section.
_SECTION_KEYWORDS = {
    "education",
    "experience",
    "work experience",
    "professional experience",
    "employment",
    "internships",
    "projects",
    "personal projects",
    "academic projects",
    "skills",
    "technical skills",
    "skills & certifications",
    "certifications",
    "certificates",
    "publications",
    "research",
    "achievements",
    "awards",
    "honors",
    "leadership",
    "extracurricular",
    "extracurriculars",
    "activities",
    "volunteering",
    "volunteer experience",
    "coursework",
    "summary",
    "objective",
    "profile",
    "interests",
    "languages",
}

#: Sections where every non-bullet line is its own heading-only entry
#: (a "Languages: Python, SQL" line is a claim in itself).
_LINE_PER_ENTRY_SECTIONS = {
    "skills",
    "technical skills",
    "certifications",
    "certificates",
    "education",
    "publications",
    "coursework",
    "languages",
    "interests",
}

_BULLET_GLYPHS = "•◦▪‣·∙●○–—*"

_YEAR_RE = re.compile(r"(?:19|20)\d{2}")
_DATE_TAIL_RE = re.compile(
    r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+)?"
    r"(?:19|20)\d{2}\s*[–—-]?\s*"
    r"(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+)?"
    r"(?:(?:19|20)\d{2}|[Pp]resent|[Cc]urrent)?\s*$"
)

_CONTACT_RE = re.compile(
    r"@|linkedin\.com|github\.com|(?:\+?\d[\d ()\-]{7,})|https?://|www\."
)

#: A line that is NOTHING BUT a date range ("May 2024 - Aug 2024",
#: "2021 – Present") — belongs to the heading above it, never a new entry.
_DATE_ONLY_RE = re.compile(
    r"^(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s*)?"
    r"(?:19|20)\d{2}\s*[–—-]+\s*"
    r"(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s*)?"
    r"(?:(?:19|20)\d{2}|[Pp]resent|[Cc]urrent|[Oo]ngoing)$"
)


def _normalize(line: str) -> str:
    return re.sub(r"[^a-z& ]", "", line.strip().lower()).strip()


def _section_name(line: str) -> str | None:
    """The section this line starts, or None."""
    stripped = line.strip().strip(":").strip()
    if not stripped or len(stripped) > 40:
        return None
    norm = _normalize(stripped)
    # Singular/plural tolerant: "Publication" matches "publications".
    variants = {norm, norm + "s"}
    if norm.endswith("s"):
        variants.add(norm[:-1])
    if variants & _SECTION_KEYWORDS:
        return stripped
    # ALL-CAPS-ish short lines containing a keyword ("TECHNICAL SKILLS  ")
    letters = [c for c in stripped if c.isalpha()]
    if letters and all(c.isupper() for c in letters):
        for kw in _SECTION_KEYWORDS:
            if kw in norm or kw in norm + "s":
                return stripped
    return None


def _is_bullet_line(line: str) -> bool:
    s = line.strip()
    if len(s) < 3:
        return False
    first = s[0]
    if first in _BULLET_GLYPHS:
        return True
    # PDF extractors map list markers to arbitrary glyphs (seen: \x7f).
    # Any non-alphanumeric single marker followed by a space counts.
    return not first.isalnum() and first not in "([<{\"'#$%&/@\\" and s[1] == " "


def _strip_bullet(line: str) -> str:
    return line.strip().lstrip(_BULLET_GLYPHS + "\x7f\x95").strip()


def _looks_like_new_entry(line: str) -> bool:
    """In experience/projects, does a non-bullet line start a NEW entry
    (vs. continuing the previous wrapped bullet)?"""
    s = line.strip()
    if not s or not s[0].isupper():
        return False
    return bool("|" in s or _DATE_TAIL_RE.search(s) or len(s) <= 60)


def _entry_date(heading: str) -> str:
    m = _YEAR_RE.search(heading)
    return m.group(0) if m else ""


def parse_text(text: str) -> ParsedResume:
    """Rebuild resume structure from flat text (PDF-extracted or .txt)."""
    raw_lines = [ln.rstrip() for ln in text.splitlines()]
    lines = [ln for ln in raw_lines if ln.strip()]
    if not lines:
        raise ReceiptsError("The resume is empty after text extraction.")

    # Name: first line that isn't contact info.
    name = ""
    for ln in lines[:5]:
        if not _CONTACT_RE.search(ln) and _section_name(ln) is None:
            name = ln.strip()
            break

    sections: list[ResumeSection] = []
    current_section: str | None = None
    entries: list[ResumeEntry] = []
    heading = ""
    bullets: list[ResumeBullet] = []

    def flush_entry() -> None:
        nonlocal heading, bullets
        if heading or bullets:
            entries.append(
                ResumeEntry(
                    heading=heading,
                    date=_entry_date(heading),
                    bullets=bullets,
                    heading_raw=heading,
                )
            )
        heading = ""
        bullets = []

    def flush_section() -> None:
        nonlocal entries
        flush_entry()
        if current_section is not None and entries:
            sections.append(ResumeSection(name=current_section, entries=entries))
        entries = []

    for line in lines:
        sec = _section_name(line)
        if sec is not None:
            flush_section()
            current_section = sec
            continue
        if current_section is None:
            continue  # contact header before the first section

        line_per_entry = _normalize(current_section) in _LINE_PER_ENTRY_SECTIONS

        if _is_bullet_line(line):
            bullets.append(ResumeBullet(text=_strip_bullet(line), raw_tex=line))
        elif line_per_entry:
            # Skills/certs/education: every line is a claim of its own.
            flush_entry()
            heading = line.strip()
            flush_entry()
        elif heading and not bullets and _DATE_ONLY_RE.match(line.strip()):
            heading = f"{heading} | {line.strip()}"  # the heading's date line
        elif not bullets and heading and not _looks_like_new_entry(line):
            heading = f"{heading} | {line.strip()}"  # wrapped heading line
        elif bullets and not _looks_like_new_entry(line):
            # Wrapped continuation of the previous bullet.
            last = bullets[-1]
            bullets[-1] = ResumeBullet(
                text=f"{last.text} {line.strip()}",
                raw_tex=f"{last.raw_tex} {line.strip()}",
            )
        else:
            flush_entry()
            heading = line.strip()

    flush_section()

    if not sections:
        raise ReceiptsError(
            "Could not find any resume sections (Education, Experience,"
            " Projects, Skills...) in the text. If this is a scanned/image"
            " PDF, export a text-based PDF or use the .tex source."
        )
    return ParsedResume(name=name, sections=sections)


def parse_pdf(path: Path) -> ParsedResume:
    """Extract text from a PDF resume and parse its structure."""
    from pypdf import PdfReader  # verified against installed pypdf 6.x

    try:
        reader = PdfReader(str(path))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as exc:
        raise ReceiptsError(f"Could not read '{path.name}' as a PDF: {exc}") from None

    if len(text.strip()) < 100:
        raise ReceiptsError(
            f"'{path.name}' has (almost) no extractable text — it is likely a"
            " scanned/image PDF. Export a text-based PDF from your editor,"
            " or use the .tex source."
        )
    return parse_text(text)
