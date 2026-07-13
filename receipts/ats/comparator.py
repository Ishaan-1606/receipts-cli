"""Before/after ATS comparison — score original vs rewritten, report deltas."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from receipts.ats.scorer import (
    ATSScore,
    score_tex_file,
    score_tex_string,
)


@dataclass(frozen=True)
class DimensionDelta:
    name: str
    before: int
    after: int
    delta: int
    detail_before: str
    detail_after: str


@dataclass(frozen=True)
class ComparisonReport:
    before: ATSScore
    after: ATSScore
    deltas: list[DimensionDelta]
    composite_delta: float
    improved: bool

    @property
    def summary(self) -> str:
        direction = "+" if self.composite_delta >= 0 else ""
        lines = [
            f"Composite: {self.before.composite:.1f} → {self.after.composite:.1f} "
            f"({direction}{self.composite_delta:.1f})",
            "",
        ]
        for d in self.deltas:
            arrow = "+" if d.delta >= 0 else ""
            lines.append(
                f"  {d.name:<22} {d.before:>3} → {d.after:>3}  ({arrow}{d.delta})"
            )
        return "\n".join(lines)


def compare_scores(before: ATSScore, after: ATSScore) -> ComparisonReport:
    """Compare two ATSScore objects and produce a delta report."""
    deltas: list[DimensionDelta] = []

    for dim_before in before.dimensions:
        dim_after = after.dimension(dim_before.name)
        if dim_after is None:
            continue
        deltas.append(
            DimensionDelta(
                name=dim_before.name,
                before=dim_before.score,
                after=dim_after.score,
                delta=dim_after.score - dim_before.score,
                detail_before=dim_before.detail,
                detail_after=dim_after.detail,
            )
        )

    composite_delta = round(after.composite - before.composite, 1)

    return ComparisonReport(
        before=before,
        after=after,
        deltas=deltas,
        composite_delta=composite_delta,
        improved=composite_delta > 0,
    )


def compare_tex_files(
    before_path: Path,
    after_path: Path,
    jd_text: str,
) -> ComparisonReport:
    """Score two .tex files against the same JD and compare."""
    before_score = score_tex_file(before_path, jd_text)
    after_score = score_tex_file(after_path, jd_text)
    return compare_scores(before_score, after_score)


def compare_tex_strings(
    before_tex: str,
    after_tex: str,
    jd_text: str,
) -> ComparisonReport:
    """Score two TeX strings against the same JD and compare."""
    before_score = score_tex_string(before_tex, jd_text)
    after_score = score_tex_string(after_tex, jd_text)
    return compare_scores(before_score, after_score)
