"""Extract verifiable claims from parsed resume bullets.

Three kinds of claims are pulled:

* **numeric** — percentages, counts, latency, durations, ratios
  (``"~40%"``, ``"12 microservices"``, ``"sub-2s"``).
* **technology** — specific tools, frameworks, languages, platforms
  (``"FastAPI"``, ``"ChromaDB"``, ``"React"``).
* **contextual** — whole-bullet claims from sections where code evidence
  is unlikely (education, work experience, certifications, etc.). These
  exist so the AMA interviewer can still quiz on them.

Each claim carries surrounding context so the verifier (Phase 4) can
search the knowledge base for supporting evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from receipts.resume.tex_parser import ParsedResume

# ---------------------------------------------------------------------------
# Section classification
# ---------------------------------------------------------------------------

_CODE_SECTION_KEYWORDS = ["project"]
_EXPERIENCE_SECTION_KEYWORDS = ["experience", "work", "internship", "employment"]
_EDUCATION_SECTION_KEYWORDS = ["education"]
_SKILLS_SECTION_KEYWORDS = ["skill", "technical"]
_NOPROBE_SECTION_KEYWORDS = [
    "certification",
    "publication",
    "award",
    "honor",
    "extracurricular",
    "leadership",
    "volunteer",
    "achievement",
    "activity",
]


def classify_section(section_name: str) -> str:
    """Classify a resume section into a category for verification/AMA behavior.

    Returns one of: ``"project"``, ``"experience"``, ``"education"``,
    ``"skills"``, ``"other"``.
    """
    lower = section_name.lower()
    for kw in _CODE_SECTION_KEYWORDS:
        if kw in lower:
            return "project"
    for kw in _EXPERIENCE_SECTION_KEYWORDS:
        if kw in lower:
            return "experience"
    for kw in _EDUCATION_SECTION_KEYWORDS:
        if kw in lower:
            return "education"
    for kw in _SKILLS_SECTION_KEYWORDS:
        if kw in lower:
            return "skills"
    for kw in _NOPROBE_SECTION_KEYWORDS:
        if kw in lower:
            return "other"
    return "other"


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Claim:
    section: str
    entry_heading: str
    bullet_text: str
    claim_type: str  # "numeric" | "technology" | "contextual"
    value: str  # the extracted token: "~40%", "FastAPI", or bullet text
    snippet: str  # surrounding context
    section_type: str = "project"  # classify_section() result
    bullet_raw: str = ""  # raw TeX of the source bullet, for exact replacement


# ---------------------------------------------------------------------------
# Numeric extraction
# ---------------------------------------------------------------------------

_NUMERIC_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"~?\s?\d[\d,]*(?:\.\d+)?\s*%"), "percentage"),
    (re.compile(r"sub-\d[\d,]*(?:\.\d+)?\s*(?:s|ms)\b"), "latency"),
    (re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:s|ms)\s+\w+"), "latency"),
    (re.compile(r"\d[\d,]*/\d[\d,]*"), "ratio"),
    (
        re.compile(r"\d[\d,]*\s+(?:year|month|week|day|hour|minute|second)s?\b"),
        "duration",
    ),
    (re.compile(r"\d[\d,]*\+?\s+[\w./-]+(?:\s+[\w./-]+)?"), "count"),
]

_SKIP_COUNT = re.compile(r"^\d+\s*(?:pt|cm|mm|em|ex|px|rem)\b", re.IGNORECASE)


def _context(text: str, start: int, end: int) -> str:
    lo = max(0, start - 40)
    hi = min(len(text), end + 40)
    snippet = text[lo:hi]
    if lo > 0:
        sp = snippet.find(" ")
        if sp != -1 and sp < 15:
            snippet = snippet[sp + 1 :]
    if hi < len(text):
        sp = snippet.rfind(" ")
        if sp != -1 and len(snippet) - sp < 15:
            snippet = snippet[:sp]
    return snippet.strip()


def _overlaps(span: tuple[int, int], seen: list[tuple[int, int]]) -> bool:
    for s, e in seen:
        if span[0] < e and s < span[1]:
            return True
    return False


def _extract_numeric(bullet: str) -> list[tuple[str, str, str]]:
    """Return (value, snippet, category) triples."""
    found: list[tuple[str, str, str]] = []
    seen_spans: list[tuple[int, int]] = []

    for pattern, category in _NUMERIC_PATTERNS:
        for m in pattern.finditer(bullet):
            span = m.span()
            if _overlaps(span, seen_spans):
                continue
            value = m.group().strip()
            if category == "count" and _SKIP_COUNT.match(value):
                continue
            if category == "count" and re.match(r"^\d+$", value):
                continue
            seen_spans.append(span)
            found.append((value, _context(bullet, *span), category))

    return found


# ---------------------------------------------------------------------------
# Technology extraction
# ---------------------------------------------------------------------------

_KNOWN_TECH: list[str] = [
    # multi-word (longest first so they match before substrings)
    "Azure OpenAI",
    "Azure SQL",
    "Docker Compose",
    "Framer Motion",
    "Google Advanced Data Analytics",
    "Radix UI",
    "Server-Sent Events",
    "Tailwind CSS",
    "tree-sitter",
    # versioned / compound
    "Express.js",
    "GPT-4o",
    "Node.js",
    "React 18",
    # single-word frameworks / libs
    "Alembic",
    "ChromaDB",
    "Clerk",
    "Databricks",
    "Detekt",
    "Django",
    "Express",
    "FastAPI",
    "Flask",
    "Geekbench",
    "HTTPX",
    "Nginx",
    "OpenCL",
    "Pandas",
    "PostgreSQL",
    "Pydantic",
    "Pytest",
    "React",
    "Recharts",
    "Redis",
    "SQLAlchemy",
    "Sentry",
    "Snowflake",
    "Uvicorn",
    "Vite",
    "Vulkan",
    "pgvector",
    # languages
    "Java",
    "JavaScript",
    "Kotlin",
    "Python",
    "SQL",
    "TypeScript",
    # infra / concepts
    "CI/CD",
    "Docker",
    "Git",
    "HNSW",
    "JWT",
    "RAG",
    "REST",
    "SPCS",
    "SSE",
    "WebSocket",
]

# Public alias — the ATS scorer boosts these terms during keyword ranking.
KNOWN_TECH = _KNOWN_TECH

_TECH_PATTERNS: list[re.Pattern[str]] = []


def _build_tech_patterns() -> None:
    if _TECH_PATTERNS:
        return
    for tech in sorted(_KNOWN_TECH, key=len, reverse=True):
        escaped = re.escape(tech)
        _TECH_PATTERNS.append(re.compile(r"(?<![A-Za-z])" + escaped + r"(?![A-Za-z])"))


def _extract_tech(bullet: str) -> list[tuple[str, str]]:
    """Return (tech_name, snippet) pairs."""
    _build_tech_patterns()
    found: list[tuple[str, str]] = []
    seen_names: set[str] = set()
    for i, pattern in enumerate(_TECH_PATTERNS):
        tech = sorted(_KNOWN_TECH, key=len, reverse=True)[i]
        m = pattern.search(bullet)
        if m and tech not in seen_names:
            shorter = tech.split()[0] if " " in tech else None
            if shorter:
                seen_names.add(shorter)
            seen_names.add(tech)
            found.append((tech, _context(bullet, m.start(), m.end())))
    return found


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def extract_claims(
    resume: ParsedResume,
    sections: list[str] | None = None,
    entries: list[str] | None = None,
    include_skills_with_entries: bool = True,
) -> list[Claim]:
    """Pull numeric, technology, and contextual claims from every bullet.

    If *sections* is given, only bullets from matching section names are
    processed (case-insensitive substring match, so ``"project"`` matches
    ``"Projects"`` and ``"Personal Projects"``).

    If *entries* is given, only bullets whose entry heading matches one of
    the filters are processed (case-insensitive substring match, so
    ``"one more light"`` matches the "One More Light" project entry).
    Skills-type sections are still included by default so JD keyword
    matching always has the skills list to work with — pass
    ``include_skills_with_entries=False`` to disable that.

    For non-project sections (education, experience, skills, etc.), a
    ``contextual`` claim is generated per bullet so the AMA interviewer
    can still quiz on them even without code evidence.
    """
    claims: list[Claim] = []
    _filters = [s.lower() for s in sections] if sections else None
    _entry_filters = [e.lower() for e in entries] if entries else None

    for sec_name, heading, bullet in resume.all_items:
        if _filters and not any(f in sec_name.lower() for f in _filters):
            continue
        if _entry_filters:
            entry_match = any(f in heading.lower() for f in _entry_filters)
            skills_pass = (
                include_skills_with_entries and classify_section(sec_name) == "skills"
            )
            if not entry_match and not skills_pass:
                continue

        sec_type = classify_section(sec_name)
        has_specific_claims = False

        for value, snippet, _cat in _extract_numeric(bullet.text):
            claims.append(
                Claim(
                    section=sec_name,
                    entry_heading=heading,
                    bullet_text=bullet.text,
                    claim_type="numeric",
                    value=value,
                    snippet=snippet,
                    section_type=sec_type,
                    bullet_raw=bullet.raw_tex,
                )
            )
            has_specific_claims = True

        for tech, snippet in _extract_tech(bullet.text):
            claims.append(
                Claim(
                    section=sec_name,
                    entry_heading=heading,
                    bullet_text=bullet.text,
                    claim_type="technology",
                    value=tech,
                    snippet=snippet,
                    section_type=sec_type,
                    bullet_raw=bullet.raw_tex,
                )
            )
            has_specific_claims = True

        if not has_specific_claims and sec_type != "project":
            claims.append(
                Claim(
                    section=sec_name,
                    entry_heading=heading,
                    bullet_text=bullet.text,
                    claim_type="contextual",
                    value=bullet.text[:120],
                    snippet=bullet.text,
                    section_type=sec_type,
                    bullet_raw=bullet.raw_tex,
                )
            )

    return claims
