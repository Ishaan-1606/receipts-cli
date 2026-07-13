"""JD keyword gap analysis grounded in code evidence.

Given a job description, extract technical keywords and report which
ones the resume already covers, which the codebase can justify adding,
and which have no support in either place.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from receipts.llm.json_utils import parse_json_loose
from receipts.llm.provider import CompletionResult, LLMProvider
from receipts.resume.tex_parser import ParsedResume
from receipts.verify.kb import KnowledgeBase

_EXTRACT_SYSTEM = """\
Extract the key technical skills, tools, frameworks, and qualifications \
from this job description. Return ONLY concrete, specific skills \
(e.g. "React", "PostgreSQL", "CI/CD", "REST APIs") — no soft skills \
or generic phrases.

Respond with a JSON array: ["skill1", "skill2", ...]
"""


@dataclass(frozen=True)
class KeywordGapItem:
    keyword: str
    in_resume: bool
    in_codebase: bool
    suggestion: str


@dataclass(frozen=True)
class KeywordGapReport:
    items: list[KeywordGapItem]
    completion: CompletionResult | None = None

    @property
    def addable(self) -> list[KeywordGapItem]:
        """Keywords the code supports but resume doesn't mention."""
        return [i for i in self.items if not i.in_resume and i.in_codebase]

    @property
    def ungrounded(self) -> list[KeywordGapItem]:
        """Keywords the resume claims but code doesn't back up."""
        return [i for i in self.items if i.in_resume and not i.in_codebase]

    @property
    def gaps(self) -> list[KeywordGapItem]:
        """Keywords in the JD absent from both resume and codebase."""
        return [i for i in self.items if not i.in_resume and not i.in_codebase]


def _extract_jd_keywords(
    jd_text: str, provider: LLMProvider
) -> tuple[list[str], CompletionResult]:
    completion = provider.complete(_EXTRACT_SYSTEM, jd_text, json_mode=True)
    try:
        keywords = parse_json_loose(completion.text)
        if isinstance(keywords, list):
            return [str(k) for k in keywords], completion
        # Some models wrap the array: {"skills": [...]} or {"keywords": [...]}
        if isinstance(keywords, dict):
            for value in keywords.values():
                if isinstance(value, list):
                    return [str(k) for k in value], completion
    except (ValueError, json.JSONDecodeError, AttributeError):
        pass
    return [], completion


def _resume_text(resume: ParsedResume) -> str:
    """Flatten the parsed resume into a single searchable string."""
    parts: list[str] = []
    for sec in resume.sections:
        parts.append(sec.name)
        for entry in sec.entries:
            parts.append(entry.heading)
            for b in entry.bullets:
                parts.append(b.text)
    return " ".join(parts).lower()


def analyze_gap(
    jd_text: str,
    resume: ParsedResume,
    kb: KnowledgeBase,
    provider: LLMProvider,
    *,
    distance_threshold: float = 0.5,
) -> KeywordGapReport:
    """Analyse the gap between a JD, resume, and code evidence."""
    keywords, completion = _extract_jd_keywords(jd_text, provider)
    if not keywords:
        return KeywordGapReport(items=[], completion=completion)

    flat = _resume_text(resume)

    items: list[KeywordGapItem] = []
    for kw in keywords:
        in_resume = kw.lower() in flat

        results = kb.search(kw, provider, n_results=3)
        in_codebase = any(r.distance <= distance_threshold for r in results)

        if not in_resume and in_codebase:
            suggestion = f"Your code uses {kw} — consider adding it to your resume."
        elif in_resume and not in_codebase:
            suggestion = f"Resume mentions {kw} but no code evidence found."
        elif not in_resume and not in_codebase:
            suggestion = f"JD requires {kw} — not in resume or codebase."
        else:
            suggestion = f"{kw} is in your resume and backed by code."

        items.append(
            KeywordGapItem(
                keyword=kw,
                in_resume=in_resume,
                in_codebase=in_codebase,
                suggestion=suggestion,
            )
        )

    return KeywordGapReport(items=items, completion=completion)
