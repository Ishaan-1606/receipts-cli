"""Statistical validation — confidence intervals on ATS score improvement.

Uses bootstrap resampling (no scipy/numpy required). Provides confidence
intervals and a simple significance test on per-bullet score deltas.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from receipts.ats.scorer import ATSScore, BulletScore


@dataclass(frozen=True)
class ConfidenceInterval:
    mean: float
    lower: float
    upper: float
    confidence: float
    n_samples: int


@dataclass(frozen=True)
class ImprovementReport:
    keyword_match_ci: ConfidenceInterval | None
    action_verbs_ci: ConfidenceInterval | None
    quantification_ci: ConfidenceInterval | None
    composite_delta: float
    n_bullets_before: int
    n_bullets_after: int
    significant: bool

    @property
    def summary(self) -> str:
        lines = [
            f"Composite improvement: {self.composite_delta:+.1f} points",
            f"Bullets: {self.n_bullets_before} → {self.n_bullets_after}",
            f"Statistically significant: {'Yes' if self.significant else 'No'}",
            "",
        ]
        for ci, name in [
            (self.keyword_match_ci, "Keyword match"),
            (self.action_verbs_ci, "Action verbs"),
            (self.quantification_ci, "Quantification"),
        ]:
            if ci:
                lines.append(
                    f"  {name:<18} {ci.mean:+.1f} "
                    f"[{ci.lower:+.1f}, {ci.upper:+.1f}] "
                    f"({int(ci.confidence * 100)}% CI, n={ci.n_samples})"
                )
        return "\n".join(lines)


def _bootstrap_ci(
    values: list[float],
    confidence: float = 0.95,
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> ConfidenceInterval:
    """Compute bootstrap confidence interval for the mean of values."""
    rng = random.Random(seed)
    n = len(values)

    if n == 0:
        return ConfidenceInterval(
            mean=0.0, lower=0.0, upper=0.0, confidence=confidence, n_samples=0
        )

    means: list[float] = []
    for _ in range(n_bootstrap):
        sample = [rng.choice(values) for _ in range(n)]
        means.append(sum(sample) / n)

    means.sort()
    alpha = 1 - confidence
    lower_idx = int((alpha / 2) * n_bootstrap)
    upper_idx = int((1 - alpha / 2) * n_bootstrap) - 1

    actual_mean = sum(values) / n

    return ConfidenceInterval(
        mean=round(actual_mean, 2),
        lower=round(means[lower_idx], 2),
        upper=round(means[upper_idx], 2),
        confidence=confidence,
        n_samples=n,
    )


def _bullet_metric_deltas(
    before_bullets: list[BulletScore],
    after_bullets: list[BulletScore],
) -> dict[str, list[float]]:
    """Compute per-bullet metric differences (paired where possible, then extras)."""
    n = min(len(before_bullets), len(after_bullets))

    verb_deltas: list[float] = []
    quant_deltas: list[float] = []

    for i in range(n):
        verb_deltas.append(
            float(after_bullets[i].has_action_verb)
            - float(before_bullets[i].has_action_verb)
        )
        quant_deltas.append(
            float(after_bullets[i].has_number) - float(before_bullets[i].has_number)
        )

    for i in range(n, len(after_bullets)):
        verb_deltas.append(float(after_bullets[i].has_action_verb))
        quant_deltas.append(float(after_bullets[i].has_number))

    return {"action_verbs": verb_deltas, "quantification": quant_deltas}


def compute_improvement(
    before: ATSScore,
    after: ATSScore,
    confidence: float = 0.95,
    n_bootstrap: int = 1000,
) -> ImprovementReport:
    """Compute statistical improvement report between two scores."""
    composite_delta = after.composite - before.composite

    kw_before = before.dimension("keyword_match")
    kw_after = after.dimension("keyword_match")
    keyword_ci = None
    if kw_before and kw_after:
        kw_delta = kw_after.score - kw_before.score
        keyword_ci = ConfidenceInterval(
            mean=float(kw_delta),
            lower=float(kw_delta),
            upper=float(kw_delta),
            confidence=confidence,
            n_samples=1,
        )

    deltas = _bullet_metric_deltas(before.bullet_scores, after.bullet_scores)

    verb_ci = None
    if deltas["action_verbs"]:
        verb_ci = _bootstrap_ci(deltas["action_verbs"], confidence, n_bootstrap)

    quant_ci = None
    if deltas["quantification"]:
        quant_ci = _bootstrap_ci(deltas["quantification"], confidence, n_bootstrap)

    significant = composite_delta > 0 and (
        (verb_ci is not None and verb_ci.lower > 0)
        or (quant_ci is not None and quant_ci.lower > 0)
        or composite_delta >= 5.0
    )

    return ImprovementReport(
        keyword_match_ci=keyword_ci,
        action_verbs_ci=verb_ci,
        quantification_ci=quant_ci,
        composite_delta=round(composite_delta, 1),
        n_bullets_before=len(before.bullet_scores),
        n_bullets_after=len(after.bullet_scores),
        significant=significant,
    )
