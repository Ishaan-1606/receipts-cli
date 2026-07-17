"""Phase 22B–E tests — enrichment, corpus summaries, query expansion, rerank.

All offline with FakeProvider. The LLM-powered features are opt-in env
flags; these tests exercise the mechanics, the caches, and — critically —
the bounded-ness guarantees (one retry hop, rerank can only reorder/drop).
"""

from __future__ import annotations

import json
from pathlib import Path

from receipts.ingest.artifact_extractor import Artifact
from receipts.llm.fake_provider import FakeProvider
from receipts.verify.enrich import contextualize_artifacts
from receipts.verify.kb import KnowledgeBase, SearchResult
from receipts.verify.query_expand import (
    expand_queries,
    hyde_snippet,
    reformulate,
)
from receipts.verify.rerank import rerank
from receipts.verify.summaries import (
    build_facts_artifact,
    build_hierarchical_summaries,
    build_import_map_artifact,
)
from receipts.verify.verifier import _retrieve_evidence


def _artifact(name: str = "fn", code: str = "def fn(): pass", **kw) -> Artifact:
    return Artifact(
        rel_path=kw.get("rel_path", "src/mod.py"),
        language=kw.get("language", "python"),
        kind=kw.get("kind", "function"),
        name=name,
        start_line=1,
        end_line=3,
        code=code,
        token_estimate=10,
    )


def _complete_calls(provider: FakeProvider) -> int:
    return len([c for c in provider.calls if c.kind == "complete"])


# ---------------------------------------------------------------------------
# 22B — contextual enrichment
# ---------------------------------------------------------------------------


def test_enrich_prepends_context_line(tmp_path: Path) -> None:
    provider = FakeProvider(
        responses=[json.dumps({"context": "auth helper in src/mod.py"})]
    )
    enriched, calls = contextualize_artifacts(
        [_artifact()], provider, cache_path=tmp_path / "cache.json"
    )
    assert calls == 1
    assert enriched[0].code.startswith("[context] auth helper")
    assert "def fn(): pass" in enriched[0].code  # original code intact


def test_enrich_cache_makes_reingest_free(tmp_path: Path) -> None:
    provider = FakeProvider(responses=[json.dumps({"context": "ctx line"})])
    cache = tmp_path / "cache.json"
    first, _ = contextualize_artifacts([_artifact()], provider, cache_path=cache)
    calls_before = _complete_calls(provider)

    second, new_calls = contextualize_artifacts(
        [_artifact()], provider, cache_path=cache
    )

    assert new_calls == 0
    assert _complete_calls(provider) == calls_before
    assert second[0].code == first[0].code  # deterministic → sync sees no change


def test_enrich_skips_synthetic_and_already_enriched(tmp_path: Path) -> None:
    provider = FakeProvider()
    facts = _artifact(kind="facts", code="CODE FACTS: 40 routes")
    wrapped = _artifact(code="[context] already done\ndef fn(): pass")
    out, calls = contextualize_artifacts(
        [facts, wrapped], provider, cache_path=tmp_path / "c.json"
    )
    assert calls == 0
    assert out[0].code == facts.code
    assert out[1].code == wrapped.code  # never double-wrapped


def test_enrich_falls_back_mechanically_on_garbage(tmp_path: Path) -> None:
    provider = FakeProvider(responses=["not json {{{"])
    out, _ = contextualize_artifacts(
        [_artifact(name="parse_x")], provider, cache_path=tmp_path / "c.json"
    )
    assert out[0].code.startswith("[context] function parse_x in src/mod.py")


# ---------------------------------------------------------------------------
# 22C — corpus-level artifacts
# ---------------------------------------------------------------------------


def test_facts_artifact_from_fixture_repo(fixture_repo: Path) -> None:
    art = build_facts_artifact(fixture_repo)
    assert art is not None
    assert art.kind == "facts"
    assert "CODE FACTS" in art.code
    assert art.rel_path.startswith("[repo]")


def test_import_map_artifact() -> None:
    arts = [
        _artifact(
            rel_path="app/main.py",
            code="from fastapi import FastAPI\nimport sqlalchemy\n",
        ),
        _artifact(rel_path="app/ui.py", code="print('no imports here')"),
    ]
    art = build_import_map_artifact(arts)
    assert art is not None
    assert "app/main.py -> fastapi, sqlalchemy" in art.code
    assert "app/ui.py" not in art.code  # nothing to report


def test_hierarchical_summaries_and_cache(tmp_path: Path) -> None:
    responses = [json.dumps({"summary": f"summary {i}"}) for i in range(10)]
    provider = FakeProvider(responses=responses)
    arts = [
        _artifact(rel_path="backend/api.py", name="route"),
        _artifact(rel_path="frontend/app.ts", name="App", language="typescript"),
    ]
    cache = tmp_path / "sum.json"

    out = build_hierarchical_summaries(arts, provider, cache_path=cache)

    kinds = [a.kind for a in out]
    assert all(k == "summary" for k in kinds)
    names = {a.name for a in out}
    # 2 files + 2 dirs + 1 repo-level summary
    assert {
        "backend/api.py",
        "frontend/app.ts",
        "backend/",
        "frontend/",
        "<repository>",
    } <= names
    repo = next(a for a in out if a.name == "<repository>")
    assert repo.code.startswith("REPOSITORY ARCHITECTURE:")

    calls_before = _complete_calls(provider)
    out2 = build_hierarchical_summaries(arts, provider, cache_path=cache)
    assert _complete_calls(provider) == calls_before  # fully cached
    assert {a.code for a in out2} == {a.code for a in out}


# ---------------------------------------------------------------------------
# 22D — query expansion / HyDE / bounded retry
# ---------------------------------------------------------------------------


def test_expand_and_hyde_and_reformulate_parse() -> None:
    provider = FakeProvider(
        responses=[
            json.dumps({"queries": ["redis cache get", "cache decorator", ""]}),
            json.dumps({"code": "cache = Redis()\n@cached(ttl=60)"}),
            json.dumps({"query": "memoization lru_cache"}),
        ]
    )
    assert expand_queries("built a caching layer", provider) == [
        "redis cache get",
        "cache decorator",
    ]
    assert "Redis()" in hyde_snippet("built a caching layer", provider)
    assert reformulate("built a caching layer", provider) == "memoization lru_cache"


def test_expand_garbage_degrades_to_empty() -> None:
    provider = FakeProvider(responses=["{{{", "{{{", "{{{"])
    assert expand_queries("x", provider) == []
    assert hyde_snippet("x", provider) == ""
    assert reformulate("x", provider) == ""


def test_retrieve_evidence_expansion_finds_via_rewrites(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("RECEIPTS_QUERY_EXPANSION", "1")
    monkeypatch.setenv("RECEIPTS_RERANK", "0")

    kb = KnowledgeBase(tmp_path)
    embed_provider = FakeProvider()
    kb.add_artifacts(
        [_artifact(name="cache_layer", code="def get(): redis_client.get(key)")]
        + [
            _artifact(name=f"noise_{i}", code=f"def noise_{i}(): pass")
            for i in range(10)
        ],
        embed_provider,
    )

    provider = FakeProvider(
        responses=[
            json.dumps({"queries": ["redis_client get"]}),
            json.dumps({"code": "redis_client.get(key)"}),
        ]
    )
    relevant = _retrieve_evidence(
        "improved response times with caching",
        kb,
        provider,
        n_results=5,
        distance_threshold=2.0,  # accept all — this tests the plumbing
    )
    assert any(r.name == "cache_layer" for r in relevant)


def test_retry_hop_is_bounded_to_one(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RECEIPTS_QUERY_EXPANSION", "1")
    monkeypatch.setenv("RECEIPTS_RERANK", "0")

    kb = KnowledgeBase(tmp_path)
    kb.add_artifacts([_artifact()], FakeProvider())

    provider = FakeProvider(
        responses=[
            json.dumps({"queries": ["alt one"]}),
            json.dumps({"code": "snippet"}),
            json.dumps({"query": "the single retry"}),
        ]
    )
    relevant = _retrieve_evidence(
        "impossible claim",
        kb,
        provider,
        n_results=3,
        distance_threshold=-1.0,  # nothing can ever pass
    )
    assert relevant == []
    # Exactly 3 LLM calls: expand + hyde + ONE reformulation. No loop.
    assert _complete_calls(provider) == 3


def test_retrieve_evidence_default_path_uses_no_llm(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("RECEIPTS_QUERY_EXPANSION", raising=False)
    monkeypatch.delenv("RECEIPTS_RERANK", raising=False)

    kb = KnowledgeBase(tmp_path)
    kb.add_artifacts([_artifact()], FakeProvider())
    provider = FakeProvider()

    _retrieve_evidence("claim", kb, provider, n_results=3, distance_threshold=2.0)
    assert _complete_calls(provider) == 0  # flags off → zero LLM calls


# ---------------------------------------------------------------------------
# 22E — rerank
# ---------------------------------------------------------------------------


def _result(i: int) -> SearchResult:
    return SearchResult(
        artifact_id=f"id{i}",
        rel_path=f"src/f{i}.py",
        kind="function",
        name=f"fn{i}",
        language="python",
        start_line=1,
        end_line=2,
        code=f"def fn{i}(): pass",
        distance=0.1 * i,
    )


def test_rerank_reorders_and_drops_only() -> None:
    provider = FakeProvider(responses=[json.dumps({"keep": [7, 2, 99, 2]})])
    candidates = [_result(i) for i in range(1, 9)]

    kept = rerank("claim", candidates, provider, keep=5)

    # 99 is out of range and the duplicate 2 is ignored — nothing invented.
    assert [r.artifact_id for r in kept] == ["id7", "id2"]


def test_rerank_parse_failure_keeps_original_order() -> None:
    provider = FakeProvider(responses=["definitely not json"])
    candidates = [_result(i) for i in range(1, 9)]
    kept = rerank("claim", candidates, provider, keep=5)
    assert [r.artifact_id for r in kept] == ["id1", "id2", "id3", "id4", "id5"]


def test_rerank_small_pool_skips_llm() -> None:
    provider = FakeProvider()
    candidates = [_result(1), _result(2)]
    kept = rerank("claim", candidates, provider, keep=5)
    assert kept == candidates
    assert _complete_calls(provider) == 0
