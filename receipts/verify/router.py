"""Multi-repo verification routing.

Resumes list 2–5 projects, but a knowledge base holds one codebase — so
with a single KB every *other* project's claims read "unsupported" for
the wrong reason. This module maps resume entries to their own ingested
KBs and routes each bullet's claims to the right one:

- entry matched to a mapping        → verified against that repo's KB
- skills-section claims            → searched across ALL mapped KBs
- entry with no mapping            → "no codebase mapped" (plausible),
                                      zero LLM calls, zero embeds
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from receipts.errors import ReceiptsError
from receipts.llm.provider import LLMProvider
from receipts.resume.claim_extractor import Claim
from receipts.verify.kb import KnowledgeBase, SearchResult, default_kb_dir
from receipts.verify.verifier import (
    DISTANCE_THRESHOLD,
    VerificationResult,
    _short_circuit,
    group_claims_by_bullet,
    verify_bullet_claims,
    verify_claim,
)


@dataclass(frozen=True)
class EntryKBMap:
    entry_filter: str  # substring matched against entry headings
    source_path: Path


def parse_map_options(raw: list[str]) -> list[EntryKBMap]:
    """Parse repeatable ``--map "entry substring=./path"`` options."""
    maps: list[EntryKBMap] = []
    for item in raw:
        if "=" not in item:
            raise ReceiptsError(
                f'Bad --map value "{item}". Expected format:'
                ' --map "entry substring=./path/to/codebase"'
            )
        entry_filter, _, path_str = item.partition("=")
        entry_filter = entry_filter.strip()
        path_str = path_str.strip()
        if not entry_filter or not path_str:
            raise ReceiptsError(
                f'Bad --map value "{item}". Both sides of "=" are required.'
            )
        maps.append(EntryKBMap(entry_filter=entry_filter, source_path=Path(path_str)))
    return maps


class MultiKB:
    """Facade over several KBs — search merges the best evidence of all.

    Evidence paths are prefixed with the repo label so a verdict's citation
    says which codebase it came from. Quacks like ``KnowledgeBase`` for the
    parts the verifier uses (``search`` / ``count``).
    """

    def __init__(self, labeled_kbs: list[tuple[str, KnowledgeBase]]) -> None:
        self._labeled = labeled_kbs

    def search(
        self,
        query: str,
        provider: LLMProvider,
        n_results: int = 5,
    ) -> list[SearchResult]:
        merged: list[SearchResult] = []
        for label, kb in self._labeled:
            for r in kb.search(query, provider, n_results=n_results):
                merged.append(replace(r, rel_path=f"[{label}] {r.rel_path}"))
        merged.sort(key=lambda r: r.distance)
        return merged[:n_results]

    def count(self) -> int:
        return sum(kb.count() for _, kb in self._labeled)


class KBRouter:
    """Maps resume entry headings to their ingested knowledge bases."""

    def __init__(
        self,
        maps: list[EntryKBMap],
        *,
        kb_dir_fn: Callable[[Path], Path] = default_kb_dir,
    ) -> None:
        self.maps = maps
        self._kbs: list[tuple[EntryKBMap, KnowledgeBase]] = [
            (m, KnowledgeBase(kb_dir_fn(m.source_path))) for m in maps
        ]

    def empty_sources(self) -> list[Path]:
        """Mapped codebases whose KB has never been ingested."""
        return [m.source_path for m, kb in self._kbs if kb.count() == 0]

    def kb_for_entry(self, entry_heading: str) -> KnowledgeBase | None:
        lowered = entry_heading.lower()
        for m, kb in self._kbs:
            if m.entry_filter.lower() in lowered:
                return kb
        return None

    def multi_kb(self) -> MultiKB:
        return MultiKB([(m.source_path.name, kb) for m, kb in self._kbs])

    def entry_filters(self) -> list[str]:
        return [m.entry_filter for m in self.maps]


def _unmapped_result(claim: Claim) -> VerificationResult:
    short = _short_circuit(claim)
    if short is not None:
        return short
    return VerificationResult(
        claim=claim,
        verdict="plausible",
        explanation=(
            "No codebase mapped for this entry — claim is plausible but"
            " unverifiable. Map one with --map to verify it."
        ),
        evidence=[],
        llm_used=False,
    )


def verify_claims_routed(
    claims: list[Claim],
    router: KBRouter,
    provider: LLMProvider,
    *,
    distance_threshold: float = DISTANCE_THRESHOLD,
    batch: bool = False,
    on_progress: Callable[[int, int], None] | None = None,
) -> list[VerificationResult]:
    """Verify claims, routing each bullet to its entry's knowledge base.

    Skills-section bullets search across every mapped KB (a skill is
    demonstrated if ANY of your projects uses it). Bullets from entries
    with no mapping are classified without spending a single token.
    """
    results: list[VerificationResult] = []
    groups = group_claims_by_bullet(claims)
    done = 0

    for group in groups:
        first = group[0]
        sec_type = getattr(first, "section_type", "project")

        kb: KnowledgeBase | MultiKB | None
        if sec_type == "skills":
            kb = router.multi_kb()
        else:
            kb = router.kb_for_entry(first.entry_heading)

        if kb is None:
            results.extend(_unmapped_result(c) for c in group)
        elif batch:
            results.extend(
                verify_bullet_claims(
                    group, kb, provider, distance_threshold=distance_threshold
                )
            )
        else:
            results.extend(
                verify_claim(c, kb, provider, distance_threshold=distance_threshold)
                for c in group
            )

        done += len(group)
        if on_progress is not None:
            on_progress(done, len(claims))

    return results
