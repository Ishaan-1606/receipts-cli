"""LLM-as-reranker (Phase 22E) — sharpen the top of the retrieval pile.

Similarity ranking is approximate: the truly relevant chunk is usually in
the top 20 but not always in the top 5. The reranker shows the model the
claim plus a numbered candidate list (paths, names, first lines) and asks
which candidates actually bear on the claim, in order.

Honesty properties: the reranker can only REORDER and DROP existing
candidates — it cannot add anything, and every candidate keeps its true
semantic distance, so the verifier's threshold still applies afterwards.
On any parse failure the original ranking is kept. OFF by default
(``RECEIPTS_RERANK=1`` to enable); works on Ollama/Gemini — no
cross-encoder dependency.
"""

from __future__ import annotations

import json
import os

from receipts.llm.json_utils import parse_json_loose
from receipts.llm.provider import LLMProvider
from receipts.verify.kb import SearchResult

_RERANK_SYSTEM = """\
You rank code-search candidates by relevance to a claim. You will get the
claim and a numbered list of code chunks. Reply with the numbers of the
chunks MOST relevant to judging the claim, best first. Only include
genuinely relevant ones — fewer is fine.

Respond in JSON: {"keep": [3, 1, 7]}
"""


def rerank_enabled() -> bool:
    """22E toggle — off unless RECEIPTS_RERANK=1."""
    return os.environ.get("RECEIPTS_RERANK", "0").strip() == "1"


def rerank(
    claim_text: str,
    candidates: list[SearchResult],
    provider: LLMProvider,
    *,
    keep: int = 5,
) -> list[SearchResult]:
    """Rerank candidates for the claim; fall back to input order on failure."""
    if len(candidates) <= keep:
        return candidates

    lines = [f"CLAIM: {claim_text}", "", "CANDIDATES:"]
    for i, r in enumerate(candidates, 1):
        head = " ".join(r.code[:220].split())
        lines.append(f"[{i}] {r.rel_path} :: {r.name} ({r.kind}) — {head}")

    try:
        completion = provider.complete(_RERANK_SYSTEM, "\n".join(lines), json_mode=True)
        parsed = parse_json_loose(completion.text)
        raw = parsed.get("keep", [])
        picked: list[SearchResult] = []
        seen: set[int] = set()
        for idx in raw if isinstance(raw, list) else []:
            try:
                pos = int(idx)
            except (TypeError, ValueError):
                continue
            if 1 <= pos <= len(candidates) and pos not in seen:
                seen.add(pos)
                picked.append(candidates[pos - 1])
        if picked:
            return picked[:keep]
    except (ValueError, json.JSONDecodeError, AttributeError, Exception):
        pass
    return candidates[:keep]
