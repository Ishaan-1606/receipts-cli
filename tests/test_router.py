"""Multi-repo routing tests — each entry verified against its own KB."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from receipts.errors import ReceiptsError
from receipts.ingest.artifact_extractor import Artifact
from receipts.llm.fake_provider import FakeProvider
from receipts.resume.claim_extractor import Claim
from receipts.verify.kb import KnowledgeBase
from receipts.verify.router import (
    EntryKBMap,
    KBRouter,
    MultiKB,
    parse_map_options,
    verify_claims_routed,
)


def _artifact(rel_path: str, name: str, code: str) -> Artifact:
    return Artifact(
        rel_path=rel_path,
        language="python",
        kind="function",
        name=name,
        start_line=1,
        end_line=10,
        code=code,
        token_estimate=20,
    )


def _seed_kb(path: Path, artifacts: list[Artifact], provider) -> KnowledgeBase:
    kb = KnowledgeBase(path)
    kb.add_artifacts(artifacts, provider)
    return kb


def _claim(
    entry: str,
    value: str = "FastAPI",
    section_type: str = "project",
    bullet: str | None = None,
) -> Claim:
    return Claim(
        section="Projects" if section_type == "project" else "Skills",
        entry_heading=entry,
        bullet_text=bullet or f"Built things with {value}.",
        claim_type="technology",
        value=value,
        snippet=f"Built things with {value}.",
        section_type=section_type,
    )


def _router(tmp_path, provider) -> KBRouter:
    """Two mapped repos: oml (FastAPI code) and receipts (Chroma code)."""
    (tmp_path / "oml").mkdir()
    (tmp_path / "receipts").mkdir()
    _seed_kb(
        tmp_path / "kb_oml",
        [_artifact("app/main.py", "create_app", "from fastapi import FastAPI")],
        provider,
    )
    _seed_kb(
        tmp_path / "kb_receipts",
        [_artifact("verify/kb.py", "KnowledgeBase", "import chromadb")],
        provider,
    )

    def kb_dir_fn(source: Path) -> Path:
        return tmp_path / f"kb_{source.name}"

    return KBRouter(
        [
            EntryKBMap("one more light", tmp_path / "oml"),
            EntryKBMap("receipts", tmp_path / "receipts"),
        ],
        kb_dir_fn=kb_dir_fn,
    )


# --- parse_map_options ------------------------------------------------------


def test_parse_map_options_ok():
    maps = parse_map_options(["one more light=./oml", "receipts=."])
    assert maps[0].entry_filter == "one more light"
    assert maps[0].source_path == Path("./oml")
    assert maps[1].entry_filter == "receipts"


def test_parse_map_missing_equals():
    with pytest.raises(ReceiptsError, match="Expected format"):
        parse_map_options(["one more light"])


def test_parse_map_empty_sides():
    with pytest.raises(ReceiptsError, match="Both sides"):
        parse_map_options(["=./oml"])
    with pytest.raises(ReceiptsError, match="Both sides"):
        parse_map_options(["entry="])


# --- MultiKB ----------------------------------------------------------------


def test_multi_kb_merges_and_labels(tmp_path):
    provider = FakeProvider()
    kb_a = _seed_kb(
        tmp_path / "a",
        [_artifact("app/main.py", "create_app", "from fastapi import FastAPI")],
        provider,
    )
    kb_b = _seed_kb(
        tmp_path / "b",
        [_artifact("verify/kb.py", "KnowledgeBase", "import chromadb")],
        provider,
    )

    multi = MultiKB([("oml", kb_a), ("receipts", kb_b)])
    results = multi.search("vector database chroma", provider, n_results=5)

    assert results
    paths = [r.rel_path for r in results]
    assert any(p.startswith("[oml] ") for p in paths)
    assert any(p.startswith("[receipts] ") for p in paths)
    # Sorted by distance ascending
    distances = [r.distance for r in results]
    assert distances == sorted(distances)


def test_multi_kb_respects_n_results(tmp_path):
    provider = FakeProvider()
    kb_a = _seed_kb(
        tmp_path / "a",
        [_artifact(f"f{i}.py", f"fn{i}", f"code {i}") for i in range(4)],
        provider,
    )
    kb_b = _seed_kb(
        tmp_path / "b",
        [_artifact(f"g{i}.py", f"gn{i}", f"other {i}") for i in range(4)],
        provider,
    )

    multi = MultiKB([("a", kb_a), ("b", kb_b)])
    results = multi.search("query", provider, n_results=3)

    assert len(results) == 3


def test_multi_kb_count(tmp_path):
    provider = FakeProvider()
    kb_a = _seed_kb(tmp_path / "a", [_artifact("f.py", "f", "x")], provider)
    kb_b = _seed_kb(tmp_path / "b", [_artifact("g.py", "g", "y")], provider)

    assert MultiKB([("a", kb_a), ("b", kb_b)]).count() == 2


# --- KBRouter ---------------------------------------------------------------


def test_router_matches_entry_substring(tmp_path):
    provider = FakeProvider()
    router = _router(tmp_path, provider)

    kb = router.kb_for_entry("One More Light | AI wellness platform")
    assert kb is not None
    assert router.kb_for_entry("RECEIPTS CLI | verifier") is not None
    assert router.kb_for_entry("Some Other Project") is None


def test_router_empty_sources(tmp_path):
    (tmp_path / "empty").mkdir()

    def kb_dir_fn(source: Path) -> Path:
        return tmp_path / f"kb_{source.name}"

    router = KBRouter([EntryKBMap("ghost", tmp_path / "empty")], kb_dir_fn=kb_dir_fn)

    # Phase 19: empty_sources returns display labels (URLs/aliases aren't
    # meaningful Paths), so callers print them verbatim.
    assert router.empty_sources() == ["empty"]


# --- verify_claims_routed ---------------------------------------------------


def _verdict_json(verdict: str = "verified") -> str:
    return json.dumps(
        {"verdicts": [{"index": 1, "verdict": verdict, "explanation": "e"}]}
    )


def test_routed_mapped_entry_gets_verified(tmp_path):
    provider = FakeProvider(responses=[_verdict_json()])
    router = _router(tmp_path, provider)
    claims = [_claim("One More Light | AI wellness")]

    results = verify_claims_routed(
        claims, router, provider, distance_threshold=2.0, batch=True
    )

    assert results[0].verdict == "verified"
    assert results[0].llm_used
    assert results[0].evidence  # evidence came from the mapped KB


def test_routed_unmapped_entry_plausible_without_tokens(tmp_path):
    provider = FakeProvider()
    router = _router(tmp_path, provider)
    provider.calls.clear()  # drop the KB-seeding embed calls
    claims = [_claim("Totally Different Project")]

    results = verify_claims_routed(claims, router, provider, batch=True)

    assert results[0].verdict == "plausible"
    assert "No codebase mapped" in results[0].explanation
    assert not results[0].llm_used
    assert not provider.calls  # zero embeds, zero completions


def test_routed_education_short_circuit_survives(tmp_path):
    provider = FakeProvider()
    router = _router(tmp_path, provider)
    provider.calls.clear()  # drop the KB-seeding embed calls
    claim = Claim(
        section="Education",
        entry_heading="VIT Chennai",
        bullet_text="B.Tech CS, CGPA 9.1",
        claim_type="contextual",
        value="B.Tech CS, CGPA 9.1",
        snippet="B.Tech CS, CGPA 9.1",
        section_type="education",
    )

    results = verify_claims_routed([claim], router, provider, batch=True)

    assert results[0].verdict == "plausible"
    assert "No code verification possible" in results[0].explanation
    assert not provider.calls


def test_routed_skills_search_all_kbs(tmp_path):
    provider = FakeProvider(responses=[_verdict_json()])
    router = _router(tmp_path, provider)
    claims = [_claim("Languages", section_type="skills", value="ChromaDB")]

    results = verify_claims_routed(
        claims, router, provider, distance_threshold=2.0, batch=True
    )

    assert results[0].llm_used
    # Evidence rel_paths carry the repo label from the MultiKB facade
    assert any("[" in e.rel_path for e in results[0].evidence)


def test_routed_unbatched_parity(tmp_path):
    single = json.dumps({"verdict": "verified", "explanation": "e", "cited_ids": []})
    provider = FakeProvider(responses=[single])
    router = _router(tmp_path, provider)
    claims = [_claim("One More Light")]

    results = verify_claims_routed(
        claims, router, provider, distance_threshold=2.0, batch=False
    )

    assert results[0].verdict == "verified"


def test_routed_preserves_claim_count_and_progress(tmp_path):
    provider = FakeProvider(responses=[_verdict_json(), _verdict_json()])
    router = _router(tmp_path, provider)
    claims = [
        _claim("One More Light", bullet="Bullet A with FastAPI."),
        _claim("Unmapped Thing", bullet="Bullet B with Redis.", value="Redis"),
        _claim("Receipts CLI", bullet="Bullet C with ChromaDB.", value="ChromaDB"),
    ]
    ticks: list[tuple[int, int]] = []

    results = verify_claims_routed(
        claims,
        router,
        provider,
        distance_threshold=2.0,
        batch=True,
        on_progress=lambda done, total: ticks.append((done, total)),
    )

    assert len(results) == 3
    assert ticks[-1] == (3, 3)
