"""Knowledge-base tests — Chroma-backed vector store with FakeProvider embeddings.

All tests use tmp_path for Chroma persistence so they leave no state behind.
"""

from __future__ import annotations

from pathlib import Path

from receipts.ingest.artifact_extractor import Artifact
from receipts.llm.fake_provider import FakeProvider
from receipts.verify.kb import KnowledgeBase, SearchResult, default_kb_dir


def _make_artifact(
    rel_path: str = "src/calc.py",
    kind: str = "function",
    name: str = "add",
    code: str = "def add(a, b):\n    return a + b\n",
    **kwargs,
) -> Artifact:
    return Artifact(
        rel_path=rel_path,
        language=kwargs.get("language", "python"),
        kind=kind,
        name=name,
        start_line=kwargs.get("start_line", 1),
        end_line=kwargs.get("end_line", 2),
        code=code,
        token_estimate=kwargs.get("token_estimate", 10),
    )


def test_add_and_count(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    artifacts = [_make_artifact(name="add"), _make_artifact(name="sub")]
    stored = kb.add_artifacts(artifacts, provider)
    assert stored == 2
    assert kb.count() == 2


def test_search_returns_results(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    kb.add_artifacts(
        [
            _make_artifact(name="add", code="def add(a, b): return a + b"),
            _make_artifact(name="sub", code="def sub(a, b): return a - b"),
            _make_artifact(
                name="Calculator",
                kind="class",
                code="class Calculator:\n    pass",
            ),
        ],
        provider,
    )
    results = kb.search("addition function", provider, n_results=2)
    assert len(results) == 2
    assert all(isinstance(r, SearchResult) for r in results)
    assert all(r.code for r in results)
    assert all(r.rel_path == "src/calc.py" for r in results)


def test_search_empty_kb_returns_empty(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    results = kb.search("anything", provider)
    assert results == []


def test_clear_resets_collection(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    kb.add_artifacts([_make_artifact()], provider)
    assert kb.count() == 1
    kb.clear()
    assert kb.count() == 0


def test_upsert_updates_existing_artifacts(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    v1 = _make_artifact(name="add", code="def add(a, b): return a + b")
    kb.add_artifacts([v1], provider)
    assert kb.count() == 1

    v2 = _make_artifact(name="add", code="def add(x, y): return x + y")
    kb.add_artifacts([v2], provider)
    assert kb.count() == 1

    results = kb.search("add", provider, n_results=1)
    assert "x, y" in results[0].code


def test_metadata_roundtrip(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    art = _make_artifact(
        rel_path="lib/math.ts",
        kind="function",
        name="multiply",
        language="typescript",
        start_line=10,
        end_line=15,
    )
    kb.add_artifacts([art], provider)
    results = kb.search("multiply", provider, n_results=1)
    assert len(results) == 1
    r = results[0]
    assert r.rel_path == "lib/math.ts"
    assert r.kind == "function"
    assert r.name == "multiply"
    assert r.language == "typescript"
    assert r.start_line == 10
    assert r.end_line == 15


def test_batched_add(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    artifacts = [
        _make_artifact(name=f"fn_{i}", code=f"def fn_{i}(): pass") for i in range(5)
    ]
    stored = kb.add_artifacts(artifacts, provider, batch_size=2)
    assert stored == 5
    assert kb.count() == 5
    embed_calls = [c for c in provider.calls if c.kind == "embed"]
    assert len(embed_calls) == 3  # ceil(5/2) = 3 batches


def test_default_kb_dir_is_stable(tmp_path: Path) -> None:
    d1 = default_kb_dir(tmp_path)
    d2 = default_kb_dir(tmp_path)
    assert d1 == d2
    assert tmp_path.name in d1.name


# ---------------------------------------------------------------------------
# Phase 18B — incremental sync
# ---------------------------------------------------------------------------


def _embed_calls(provider: FakeProvider) -> list:
    return [c for c in provider.calls if c.kind == "embed"]


def _arts(n: int = 3) -> list[Artifact]:
    return [
        _make_artifact(name=f"fn_{i}", code=f"def fn_{i}(): pass") for i in range(n)
    ]


def test_sync_first_run_adds_everything(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    stats = kb.sync_artifacts(_arts(), provider, source="proj")
    assert (stats.added, stats.changed, stats.unchanged, stats.removed) == (3, 0, 0, 0)
    assert stats.embedded == 3
    assert kb.count() == 3


def test_sync_unchanged_corpus_embeds_nothing(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    kb.sync_artifacts(_arts(), provider, source="proj")
    calls_before = len(_embed_calls(provider))

    stats = kb.sync_artifacts(_arts(), provider, source="proj")

    assert (stats.added, stats.changed, stats.unchanged, stats.removed) == (0, 0, 3, 0)
    assert stats.embedded == 0
    assert len(_embed_calls(provider)) == calls_before  # zero new embed calls


def test_sync_changed_artifact_reembeds_only_it(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    kb.sync_artifacts(_arts(), provider, source="proj")

    edited = _arts()
    edited[1] = _make_artifact(name="fn_1", code="def fn_1(): return 'EDITED'")
    stats = kb.sync_artifacts(edited, provider, source="proj")

    assert (stats.added, stats.changed, stats.unchanged, stats.removed) == (0, 1, 2, 0)
    last_embed = _embed_calls(provider)[-1]
    assert last_embed.texts == ["def fn_1(): return 'EDITED'"]

    results = kb.search("fn_1", provider, n_results=3)
    assert any("EDITED" in r.code for r in results)


def test_sync_removes_stale_artifacts(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    kb.sync_artifacts(_arts(3), provider, source="proj")

    stats = kb.sync_artifacts(_arts(2), provider, source="proj")

    assert stats.removed == 1
    assert stats.unchanged == 2
    assert kb.count() == 2


# ---------------------------------------------------------------------------
# Phase 18C — source labels & filtered retrieval
# ---------------------------------------------------------------------------


def test_search_source_filter_blocks_cross_contamination(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    kb.add_artifacts(
        [_make_artifact(rel_path="a/auth.py", name="login_a", code="def login(): a")],
        provider,
        source="project-a",
    )
    kb.add_artifacts(
        [_make_artifact(rel_path="b/auth.py", name="login_b", code="def login(): b")],
        provider,
        source="project-b",
    )

    unfiltered = kb.search("login", provider, n_results=5)
    assert {r.source for r in unfiltered} == {"project-a", "project-b"}

    only_a = kb.search("login", provider, n_results=5, source="project-a")
    assert only_a
    assert all(r.source == "project-a" for r in only_a)


def test_search_distance_ordering(tmp_path: Path) -> None:
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path)
    kb.add_artifacts(
        [
            _make_artifact(name="alpha", code="alpha " * 20),
            _make_artifact(name="beta", code="beta " * 20),
            _make_artifact(name="gamma", code="gamma " * 20),
        ],
        provider,
    )
    results = kb.search("alpha alpha alpha", provider, n_results=3)
    assert len(results) == 3
    distances = [r.distance for r in results]
    assert distances == sorted(distances)
