"""Propose honest rewrites for weak resume bullets.

A rewrite is only ever as strong as what the knowledge base can support.
Unsupported numbers are removed; plausible claims are softened; verified
claims stay intact. The rewriter never invents new unverifiable metrics —
but it CAN substitute numbers mined from the codebase itself (route
counts, model counts, commit history), because those are provable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from receipts.llm.json_utils import parse_json_loose
from receipts.llm.provider import CompletionResult, LLMProvider
from receipts.verify.verifier import VerificationResult

_SYSTEM = """\
You are a resume bullet rewriter. Given a bullet and its verification \
results from a code evidence check, rewrite the bullet to be honest yet \
strong.

Rules
-----
- ONLY claim what the code evidence supports. Never invent numbers.
- Remove or soften "unsupported" numeric claims.
- Remove "unsupported" technology claims from the rewrite.
- Keep "verified" claims as-is or strengthen them with evidence details.
- Soften "plausible" claims (drop exact numbers, use qualitative language).
- The rewrite must still read like a strong resume bullet: concise, \
  active voice, impact-oriented — just grounded in provable facts.
- If everything was verified, return the original bullet unchanged.

Respond in JSON:
{"rewritten": "the rewritten bullet", "explanation": "what changed and why"}
"""

_GROUNDING_TEMPLATE = """\

PROVABLE FACTS mined from the codebase and its git history. When you remove
an unprovable number, replace it with a relevant number from this list — a
provable specific beats a vague qualitative phrase. You may ONLY use numbers
that appear here or in verified claims; never any other number:
{facts}
"""

_KEYWORDS_TEMPLATE = """\

CODE-SUPPORTED KEYWORDS from the target job description (the codebase
demonstrably uses these). Weave one in ONLY where it fits the bullet's
actual content — never force or stuff them:
{keywords}
"""


@dataclass(frozen=True)
class RewriteResult:
    original: str
    rewritten: str
    explanation: str
    completion: CompletionResult | None = None
    original_raw: str = ""  # raw TeX of the source bullet, for exact replacement


def _build_user_prompt(bullet_text: str, results: list[VerificationResult]) -> str:
    parts = [f"ORIGINAL BULLET: {bullet_text}", "", "VERIFICATION RESULTS:"]
    for r in results:
        parts.append(
            f'  - {r.claim.claim_type} "{r.claim.value}": '
            f"{r.verdict} — {r.explanation}"
        )
        if r.evidence:
            for e in r.evidence[:2]:
                parts.append(f"    evidence: {e.rel_path}::{e.name}")
    return "\n".join(parts)


def _build_system_prompt(
    grounded_facts: str | None,
    addable_keywords: list[str] | None,
    extra_constraint: str | None,
) -> str:
    system = _SYSTEM
    if grounded_facts:
        system += _GROUNDING_TEMPLATE.format(facts=grounded_facts)
    if addable_keywords:
        system += _KEYWORDS_TEMPLATE.format(keywords=", ".join(addable_keywords))
    if extra_constraint:
        system += f"\nADDITIONAL CONSTRAINT:\n{extra_constraint}\n"
    return system


def rewrite_bullet(
    bullet_text: str,
    results: list[VerificationResult],
    provider: LLMProvider,
    *,
    grounded_facts: str | None = None,
    addable_keywords: list[str] | None = None,
    extra_constraint: str | None = None,
    original_raw: str = "",
) -> RewriteResult:
    """Rewrite a single bullet based on its verification results.

    ``grounded_facts`` is a pre-formatted block of provable numbers (from
    the code metrics miner / git history) the model may substitute in.
    ``addable_keywords`` are JD keywords the codebase demonstrably supports.
    ``extra_constraint`` is appended verbatim — used by the score-aware
    retry loop to pin down a regression. ``original_raw`` is the bullet's
    raw TeX, carried through so the .tex rewriter can replace it exactly.
    """
    verdicts = {r.verdict for r in results}

    if not original_raw and results:
        original_raw = getattr(results[0].claim, "bullet_raw", "")

    if verdicts == {"verified"} and not extra_constraint:
        return RewriteResult(
            original=bullet_text,
            rewritten=bullet_text,
            explanation="All claims verified — no changes needed.",
            original_raw=original_raw,
        )

    system = _build_system_prompt(grounded_facts, addable_keywords, extra_constraint)
    user_prompt = _build_user_prompt(bullet_text, results)
    completion = provider.complete(system, user_prompt, json_mode=True)

    try:
        parsed = parse_json_loose(completion.text)
        rewritten = parsed.get("rewritten", bullet_text)
        explanation = parsed.get("explanation", "")
    except (ValueError, json.JSONDecodeError, AttributeError):
        rewritten = bullet_text
        explanation = "Could not parse rewrite response."

    return RewriteResult(
        original=bullet_text,
        rewritten=rewritten,
        explanation=explanation,
        completion=completion,
        original_raw=original_raw,
    )


def rewrite_weak_bullets(
    results: list[VerificationResult],
    provider: LLMProvider,
    *,
    grounded_facts: str | None = None,
    addable_keywords: list[str] | None = None,
) -> list[RewriteResult]:
    """Rewrite bullets that have any non-verified claims."""
    by_bullet: dict[str, list[VerificationResult]] = {}
    for r in results:
        by_bullet.setdefault(r.claim.bullet_text, []).append(r)

    rewrites: list[RewriteResult] = []
    for bullet_text, bullet_results in by_bullet.items():
        verdicts = {r.verdict for r in bullet_results}
        if verdicts != {"verified"}:
            rewrites.append(
                rewrite_bullet(
                    bullet_text,
                    bullet_results,
                    provider,
                    grounded_facts=grounded_facts,
                    addable_keywords=addable_keywords,
                )
            )
    return rewrites
