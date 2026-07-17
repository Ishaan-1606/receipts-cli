"""Corpus-level intelligence (Phase 22C) — the "knows the whole repo" layer.

Single-chunk retrieval cannot evidence whole-repo claims: "microservices
architecture", "22 API routes", "modular service layer" are properties of
the corpus, not of any one function. This module synthesizes corpus-level
artifacts and stores them in the KB as first-class searchable chunks, so
retrieval can surface them exactly like code:

Zero-LLM (always on):
- a CODE FACTS chunk — Phase 12's mined counts (routes, models, components,
  tests, languages) plus git evidence when available;
- an IMPORT MAP chunk — which modules import which, a lightweight
  dependency picture.

LLM-powered (``RECEIPTS_SUMMARIES=1``, metered, cached by content hash):
- RAPTOR-style hierarchical summaries: per-file → per-directory → one
  repo-level architecture summary, each embedded as its own chunk. A claim
  about overall architecture retrieves the repo summary; a feature claim
  retrieves its module summary.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable
from pathlib import Path

from receipts.ingest.artifact_extractor import Artifact
from receipts.llm.json_utils import parse_json_loose
from receipts.llm.provider import LLMProvider

_IMPORT_RE = re.compile(
    r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+)"
    r"|import\s+.*?from\s+['\"]([^'\"]+)['\"])",
    re.MULTILINE,
)

_SUMMARY_SYSTEM = """\
You summarize code for a search index. Given the artifacts of one file (or
the summaries of one directory), write 1-2 plain sentences describing what
it does and the key technologies involved. Concrete nouns, no marketing.

Respond in JSON: {"summary": "..."}
"""

_REPO_SUMMARY_SYSTEM = """\
You are describing a repository's architecture for a search index. Given
per-directory summaries, write 3-5 sentences covering: what the project is,
the major components/layers, and the main technologies. Concrete, no fluff.

Respond in JSON: {"summary": "..."}
"""


def summaries_enabled() -> bool:
    """Hierarchical LLM summaries toggle — off unless RECEIPTS_SUMMARIES=1."""
    return os.environ.get("RECEIPTS_SUMMARIES", "0").strip() == "1"


def _tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _global_artifact(name: str, text: str) -> Artifact:
    return Artifact(
        rel_path=f"[repo] {name}",
        language="text",
        kind="facts",
        name=name,
        start_line=1,
        end_line=max(1, text.count("\n") + 1),
        code=text,
        token_estimate=_tokens(text),
    )


def build_facts_artifact(source_path: Path) -> Artifact | None:
    """CODE FACTS chunk from Phase 12's zero-LLM miners. None on failure."""
    try:
        from receipts.mine.code_metrics import mine_code_facts
        from receipts.mine.git_evidence import mine_git_evidence

        facts = mine_code_facts(source_path)
        lines = ["CODE FACTS (mined from the codebase, zero guesswork):"]
        lines.extend(facts.summary_lines())
        git_ev = mine_git_evidence(source_path)
        if git_ev.available:
            lines.extend(git_ev.summary_lines())
    except Exception:
        return None
    return _global_artifact("code-facts", "\n".join(lines))


def build_import_map_artifact(artifacts: list[Artifact]) -> Artifact | None:
    """IMPORT MAP chunk: per-file imports, a cheap dependency picture."""
    per_file: dict[str, set[str]] = {}
    for a in artifacts:
        if a.kind == "facts" or a.language == "text":
            continue
        found: set[str] = set()
        for m in _IMPORT_RE.finditer(a.code):
            target = next((g for g in m.groups() if g), "")
            if target:
                found.add(target)
        if found:
            per_file.setdefault(a.rel_path, set()).update(found)

    if not per_file:
        return None

    lines = ["IMPORT MAP (which modules depend on which):"]
    for rel_path in sorted(per_file)[:80]:  # cap — this is a sketch, not a graph db
        deps = ", ".join(sorted(per_file[rel_path])[:12])
        lines.append(f"  {rel_path} -> {deps}")
    return _global_artifact("import-map", "\n".join(lines))


def _cached_summary(
    cache: dict[str, str],
    cache_path: Path,
    key_text: str,
    system: str,
    user: str,
    provider: LLMProvider,
) -> str:
    key = hashlib.sha256(key_text.encode("utf-8", errors="replace")).hexdigest()[:16]
    hit = cache.get(key)
    if hit is not None:
        return hit
    try:
        completion = provider.complete(system, user, json_mode=True)
        parsed = parse_json_loose(completion.text)
        summary = str(parsed.get("summary", "")).strip()
    except Exception:
        summary = ""
    cache[key] = summary
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cache, indent=0), encoding="utf-8")
    tmp.replace(cache_path)
    return summary


def build_hierarchical_summaries(
    artifacts: list[Artifact],
    provider: LLMProvider,
    *,
    cache_path: Path,
    on_progress: Callable[[int, int], None] | None = None,
) -> list[Artifact]:
    """File → directory → repo summaries, each as a searchable artifact.

    Every summary is cached by a hash of its inputs, so re-ingesting an
    unchanged corpus makes zero LLM calls here.
    """
    cache: dict[str, str] = {}
    if cache_path.is_file():
        try:
            loaded = json.loads(cache_path.read_text(encoding="utf-8"))
            cache = loaded if isinstance(loaded, dict) else {}
        except (OSError, json.JSONDecodeError):
            cache = {}

    by_file: dict[str, list[Artifact]] = {}
    for a in artifacts:
        if a.kind == "facts":
            continue
        by_file.setdefault(a.rel_path, []).append(a)

    out: list[Artifact] = []
    file_summaries: dict[str, str] = {}
    total = len(by_file)
    for i, (rel_path, arts) in enumerate(sorted(by_file.items()), 1):
        heads = "\n".join(f"- {a.kind} {a.name}: {a.code[:200]}" for a in arts[:12])
        summary = _cached_summary(
            cache,
            cache_path,
            f"file:{rel_path}\n{heads}",
            _SUMMARY_SYSTEM,
            f"FILE: {rel_path}\nARTIFACTS:\n{heads}",
            provider,
        )
        if summary:
            file_summaries[rel_path] = summary
            out.append(
                Artifact(
                    rel_path=f"[summary] {rel_path}",
                    language="text",
                    kind="summary",
                    name=rel_path,
                    start_line=1,
                    end_line=1,
                    code=f"FILE SUMMARY {rel_path}: {summary}",
                    token_estimate=_tokens(summary),
                )
            )
        if on_progress is not None:
            on_progress(i, total)

    by_dir: dict[str, list[str]] = {}
    for rel_path, summary in file_summaries.items():
        top = rel_path.split("/", 1)[0] if "/" in rel_path else "."
        by_dir.setdefault(top, []).append(f"{rel_path}: {summary}")

    dir_summaries: dict[str, str] = {}
    for dir_name, entries in sorted(by_dir.items()):
        joined = "\n".join(entries[:40])
        summary = _cached_summary(
            cache,
            cache_path,
            f"dir:{dir_name}\n{joined}",
            _SUMMARY_SYSTEM,
            f"DIRECTORY: {dir_name}\nFILE SUMMARIES:\n{joined}",
            provider,
        )
        if summary:
            dir_summaries[dir_name] = summary
            out.append(
                Artifact(
                    rel_path=f"[summary] {dir_name}/",
                    language="text",
                    kind="summary",
                    name=f"{dir_name}/",
                    start_line=1,
                    end_line=1,
                    code=f"DIRECTORY SUMMARY {dir_name}/: {summary}",
                    token_estimate=_tokens(summary),
                )
            )

    if dir_summaries:
        joined = "\n".join(f"{d}: {s}" for d, s in sorted(dir_summaries.items()))
        repo_summary = _cached_summary(
            cache,
            cache_path,
            f"repo:\n{joined}",
            _REPO_SUMMARY_SYSTEM,
            f"DIRECTORY SUMMARIES:\n{joined}",
            provider,
        )
        if repo_summary:
            out.append(
                Artifact(
                    rel_path="[summary] <repository>",
                    language="text",
                    kind="summary",
                    name="<repository>",
                    start_line=1,
                    end_line=1,
                    code=f"REPOSITORY ARCHITECTURE: {repo_summary}",
                    token_estimate=_tokens(repo_summary),
                )
            )

    return out
