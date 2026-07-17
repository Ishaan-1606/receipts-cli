"""Phase 22A tests — BM25, reciprocal rank fusion, hybrid KB search.

Offline: FakeProvider's hash-based embeddings are semantically meaningless,
which is exactly the point — they simulate dense retrieval MISSING an exact
identifier, and hybrid retrieval must surface it anyway via BM25.
"""

from __future__ import annotations

from pathlib import Path

from receipts.ingest.artifact_extractor import Artifact
from receipts.llm.fake_provider import FakeProvider
from receipts.verify.bm25 import BM25Index, rrf_fuse, tokenize
from receipts.verify.kb import KnowledgeBase

# ---------------------------------------------------------------------------
# BM25 unit
# ---------------------------------------------------------------------------


def test_tokenize_splits_identifiers() -> None:
    tokens = tokenize("def kb_dir_for_url(x): return KnowledgeBase")
    assert "kb_dir_for_url" in tokens  # whole identifier survives
    assert "url" in tokens  # snake_case parts
    assert "knowledge" in tokens and "base" in tokens  # camelCase parts


def test_bm25_ranks_exact_term_first() -> None:
    index = BM25Index(
        {
            "a": "database connection pooling with retries",
            "b": "pgvector extension for semantic search in postgres",
            "c": "frontend button component with hover state",
        }
    )
    ranked = index.search("pgvector similarity")
    assert ranked, "expected at least one hit"
    assert ranked[0][0] == "b"


def test_bm25_empty_query_terms() -> None:
    index = BM25Index({"a": "some code"})
    assert index.search("零字符") == []  # no indexable tokens → no hits


def test_rrf_prefers_agreement() -> None:
    fused = rrf_fuse([["a", "b", "c"], ["b", "d", "a"]])
    assert fused[0] == "b" or fused[0] == "a"  # both appear in both lists
    # "b" is rank 2+1, "a" is rank 1+3 — b edges it out.
    assert fused[0] == "b"
    assert "d" in fused


# ---------------------------------------------------------------------------
# Hybrid KB search
# ---------------------------------------------------------------------------


def _artifact(name: str, code: str) -> Artifact:
    return Artifact(
        rel_path=f"src/{name}.py",
        language="python",
        kind="function",
        name=name,
        start_line=1,
        end_line=5,
        code=code,
        token_estimate=10,
    )


def _filler_corpus(n: int = 30) -> list[Artifact]:
    return [
        _artifact(f"fn_{i}", f"def fn_{i}():\n    return process_item({i})")
        for i in range(n)
    ]


def test_hybrid_surfaces_exact_identifier(tmp_path: Path) -> None:
    """The 22A win: an exact tech name buried by dense retrieval still
    surfaces, and it carries a REAL distance for the threshold gate."""
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    arts = _filler_corpus(30)
    arts.append(
        _artifact(
            "vector_store",
            "def connect():\n    # pgvector cosine index over embeddings\n"
            "    return PGVectorStore()",
        )
    )
    kb.add_artifacts(arts, provider, source="proj")

    results = kb.search("pgvector index", provider, n_results=5, hybrid=True)

    names = {r.name for r in results}
    assert "vector_store" in names
    hit = next(r for r in results if r.name == "vector_store")
    assert 0.0 <= hit.distance <= 2.0  # a real cosine distance, not a dummy
    # Closest-first contract preserved.
    distances = [r.distance for r in results]
    assert distances == sorted(distances)


def test_hybrid_respects_source_filter(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    kb.add_artifacts(
        [_artifact("login_a", "def login(): pgvector auth alpha")],
        provider,
        source="alpha",
    )
    kb.add_artifacts(
        [_artifact("login_b", "def login(): pgvector auth beta")],
        provider,
        source="beta",
    )

    results = kb.search(
        "pgvector auth", provider, n_results=5, source="alpha", hybrid=True
    )
    assert results
    assert all(r.source == "alpha" for r in results)


def test_hybrid_index_invalidated_by_sync(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    kb.sync_artifacts(_filler_corpus(5), provider, source="proj")
    kb.search("anything", provider, hybrid=True)  # builds the BM25 index

    fresh = _filler_corpus(5)
    fresh.append(_artifact("new_fn", "def new_fn(): uses ClickHouse client"))
    kb.sync_artifacts(fresh, provider, source="proj")

    results = kb.search("ClickHouse", provider, n_results=3, hybrid=True)
    assert any(r.name == "new_fn" for r in results)


def test_hybrid_env_toggle(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RECEIPTS_HYBRID", "0")
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    kb.add_artifacts(_filler_corpus(8), provider)

    # hybrid=None → env decides → dense-only, still returns results.
    results = kb.search("process item", provider, n_results=3)
    assert len(results) == 3
