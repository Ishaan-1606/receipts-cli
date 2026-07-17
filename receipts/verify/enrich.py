"""Contextual chunk enrichment (Phase 22B) — Anthropic's contextual retrieval.

A bare code chunk is ambiguous at query time: `def connect()` could belong
to anything. Before embedding, each artifact gets ONE generated line of
context ("connection factory for the postgres pool in backend/db") prepended
to its text, so both the embedding and the BM25 index see where the chunk
lives and what it's for.

Costs one LLM call per artifact at ingest time (free on Ollama, metered like
every other call), which is why it's OFF by default (``RECEIPTS_ENRICH=1``
to enable). Context lines are cached by the RAW chunk's content hash in the
KB directory, so re-ingesting regenerates nothing for unchanged code — the
incremental-sync guarantee survives enrichment.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from receipts.ingest.artifact_extractor import Artifact
from receipts.llm.json_utils import parse_json_loose
from receipts.llm.provider import LLMProvider

_CONTEXT_PREFIX = "[context]"

_CONTEXT_SYSTEM = """\
You label code chunks for a search index. Given a file path and a chunk of
code from that file, write ONE line (maximum 25 words) saying what the
chunk does and where it sits in the project. Plain, concrete, no fluff.

Respond in JSON: {"context": "one line here"}
"""


def enrich_enabled() -> bool:
    """Contextual enrichment toggle — off unless RECEIPTS_ENRICH=1."""
    return os.environ.get("RECEIPTS_ENRICH", "0").strip() == "1"


def _raw_hash(artifact: Artifact) -> str:
    return hashlib.sha256(artifact.code.encode("utf-8", errors="replace")).hexdigest()[
        :16
    ]


def _load_cache(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(path: Path, cache: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cache, indent=0), encoding="utf-8")
    tmp.replace(path)


def contextualize_artifacts(
    artifacts: list[Artifact],
    provider: LLMProvider,
    *,
    cache_path: Path,
    on_progress: Callable[[int, int], None] | None = None,
) -> tuple[list[Artifact], int]:
    """Prepend a generated context line to every artifact's code.

    Returns (enriched_artifacts, llm_calls_made). Cached context lines are
    reused by raw-content hash; already-enriched chunks (idempotence guard)
    pass through untouched. A failed generation falls back to a mechanical
    context line built from the path — never blocks the ingest.
    """
    cache = _load_cache(cache_path)
    calls = 0
    enriched: list[Artifact] = []

    for i, artifact in enumerate(artifacts, 1):
        if artifact.code.startswith(_CONTEXT_PREFIX) or artifact.kind in (
            "facts",
            "summary",
        ):
            # Already enriched, or a synthetic corpus-level chunk that is
            # self-describing text — never double-wrap either.
            enriched.append(artifact)
            continue

        key = _raw_hash(artifact)
        context = cache.get(key)
        if context is None:
            user = (
                f"FILE: {artifact.rel_path}\n"
                f"KIND: {artifact.kind} {artifact.name}\n"
                f"CODE:\n{artifact.code[:1500]}"
            )
            try:
                completion = provider.complete(_CONTEXT_SYSTEM, user, json_mode=True)
                calls += 1
                parsed = parse_json_loose(completion.text)
                context = str(parsed.get("context", "")).strip()
            except Exception:
                context = ""
            if not context:
                # Mechanical fallback — still better than nothing, and it
                # keeps enrichment deterministic for the sync hash.
                context = f"{artifact.kind} {artifact.name} in {artifact.rel_path}"
            context = context.splitlines()[0][:200]
            cache[key] = context
            _save_cache(cache_path, cache)

        enriched.append(
            replace(
                artifact,
                code=f"{_CONTEXT_PREFIX} {context}\n{artifact.code}",
            )
        )
        if on_progress is not None:
            on_progress(i, len(artifacts))

    return enriched, calls
