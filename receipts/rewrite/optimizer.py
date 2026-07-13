"""Score-aware rewrite optimization — never trade honesty for score.

After the honest rewriter runs, each rewrite is checked for ATS-dimension
regressions the rewrite itself introduced: losing every concrete number
the original had (quantification) or losing a strong opening verb
(action verbs). Offending bullets get ONE constrained re-prompt that pins
the regression and supplies the provable numbers the model may use. If
the retry still regresses — or weakens honesty in any way — the first
honest rewrite is kept. Max one retry per bullet, and the loop reports
what happened instead of hiding it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from receipts.ats.scorer import _NUMBER_RE, _STRONG_VERBS
from receipts.llm.provider import LLMProvider
from receipts.verify.rewriter import RewriteResult, rewrite_bullet
from receipts.verify.verifier import VerificationResult


@dataclass(frozen=True)
class OptimizedRewrite:
    result: RewriteResult
    regressions_found: list[str] = field(default_factory=list)
    retried: bool = False
    retry_fixed: bool = False


def _has_number(text: str) -> bool:
    return bool(_NUMBER_RE.search(text))


def _starts_with_strong_verb(text: str) -> bool:
    words = text.strip().split()
    if not words:
        return False
    return words[0].lower().rstrip(",.:;") in _STRONG_VERBS


def check_regressions(rewrite: RewriteResult) -> list[str]:
    """ATS dimensions where the rewrite is measurably weaker than the original."""
    if rewrite.original == rewrite.rewritten:
        return []

    regressions: list[str] = []
    if _has_number(rewrite.original) and not _has_number(rewrite.rewritten):
        regressions.append("quantification")
    if _starts_with_strong_verb(rewrite.original) and not _starts_with_strong_verb(
        rewrite.rewritten
    ):
        regressions.append("action_verbs")
    return regressions


def _retry_constraint(regressions: list[str], grounded_facts: str | None) -> str:
    parts = ["Your previous rewrite regressed on ATS dimensions:"]
    if "quantification" in regressions:
        if grounded_facts:
            parts.append(
                "- It lost all concrete numbers. Include at least one number,"
                " but ONLY from the provable facts list or verified claims."
            )
        else:
            parts.append(
                "- It lost all concrete numbers. Keep any number that was"
                " part of a verified claim; do not invent new ones."
            )
    if "action_verbs" in regressions:
        parts.append(
            "- It no longer starts with a strong action verb"
            " (architected, built, engineered, optimized, ...). Fix that."
        )
    parts.append("Honesty rules still apply and always win over score.")
    return "\n".join(parts)


def optimize_rewrites(
    rewrites: list[RewriteResult],
    results_by_bullet: dict[str, list[VerificationResult]],
    provider: LLMProvider,
    *,
    grounded_facts: str | None = None,
    addable_keywords: list[str] | None = None,
) -> list[OptimizedRewrite]:
    """Check each rewrite for ATS regressions; one constrained retry each.

    The retry is accepted only if it clears the regressions it was asked to
    fix — otherwise the original honest rewrite stands.
    """
    optimized: list[OptimizedRewrite] = []

    for rw in rewrites:
        regressions = check_regressions(rw)
        if not regressions:
            optimized.append(OptimizedRewrite(result=rw))
            continue

        bullet_results = results_by_bullet.get(rw.original, [])
        retry = rewrite_bullet(
            rw.original,
            bullet_results,
            provider,
            grounded_facts=grounded_facts,
            addable_keywords=addable_keywords,
            extra_constraint=_retry_constraint(regressions, grounded_facts),
            original_raw=getattr(rw, "original_raw", ""),
        )

        still_regressed = set(check_regressions(retry)) & set(regressions)
        if retry.rewritten != rw.original and not still_regressed:
            optimized.append(
                OptimizedRewrite(
                    result=retry,
                    regressions_found=regressions,
                    retried=True,
                    retry_fixed=True,
                )
            )
        else:
            optimized.append(
                OptimizedRewrite(
                    result=rw,
                    regressions_found=regressions,
                    retried=True,
                    retry_fixed=False,
                )
            )

    return optimized


def group_results_by_bullet(
    results: list[VerificationResult],
) -> dict[str, list[VerificationResult]]:
    by_bullet: dict[str, list[VerificationResult]] = {}
    for r in results:
        by_bullet.setdefault(r.claim.bullet_text, []).append(r)
    return by_bullet
