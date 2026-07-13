"""Batched verification tests — one KB search + one LLM call per bullet."""

from __future__ import annotations

import json

from receipts.ingest.artifact_extractor import Artifact
from receipts.llm.fake_provider import FakeProvider
from receipts.resume.claim_extractor import Claim
from receipts.verify.kb import KnowledgeBase
from receipts.verify.verifier import (
    group_claims_by_bullet,
    verify_bullet_claims,
    verify_claims,
)

BULLET = "Built 12 microservices with FastAPI and PostgreSQL."


def _kb_with_artifacts(tmp_path, provider):
    kb = KnowledgeBase(tmp_path / "kb")
    artifacts = [
        Artifact(
            rel_path="app/api.py",
            language="python",
            kind="function",
            name="create_app",
            start_line=1,
            end_line=10,
            code="from fastapi import FastAPI\ndef create_app():\n    return FastAPI()",
            token_estimate=20,
        ),
    ]
    kb.add_artifacts(artifacts, provider)
    return kb


def _claims_same_bullet() -> list[Claim]:
    def c(value, claim_type):
        return Claim(
            section="Projects",
            entry_heading="One More Light",
            bullet_text=BULLET,
            claim_type=claim_type,
            value=value,
            snippet=BULLET,
            section_type="project",
        )

    return [
        c("12 microservices", "numeric"),
        c("FastAPI", "technology"),
        c("PostgreSQL", "technology"),
    ]


def _batch_response(verdicts: list[str]) -> str:
    return json.dumps(
        {
            "verdicts": [
                {"index": i + 1, "verdict": v, "explanation": f"reason {i + 1}"}
                for i, v in enumerate(verdicts)
            ]
        }
    )


def test_batch_one_llm_call_per_bullet(tmp_path):
    provider = FakeProvider(
        responses=[_batch_response(["verified", "verified", "unsupported"])]
    )
    kb = _kb_with_artifacts(tmp_path, provider)
    claims = _claims_same_bullet()

    results = verify_bullet_claims(claims, kb, provider, distance_threshold=2.0)

    complete_calls = [c for c in provider.calls if c.kind == "complete"]
    assert len(complete_calls) == 1
    assert len(results) == 3
    assert [r.verdict for r in results] == ["verified", "verified", "unsupported"]
    assert results[0].explanation == "reason 1"


def test_batch_completion_attached_once(tmp_path):
    provider = FakeProvider(
        responses=[_batch_response(["verified", "plausible", "plausible"])]
    )
    kb = _kb_with_artifacts(tmp_path, provider)

    results = verify_bullet_claims(
        _claims_same_bullet(), kb, provider, distance_threshold=2.0
    )

    with_completion = [r for r in results if r.completion is not None]
    assert len(with_completion) == 1
    assert all(r.llm_used for r in results)


def test_batch_no_evidence_all_unsupported_without_llm(tmp_path):
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path / "kb")  # empty

    results = verify_bullet_claims(
        _claims_same_bullet(), kb, provider, distance_threshold=0.5
    )

    assert all(r.verdict == "unsupported" for r in results)
    assert all(not r.llm_used for r in results)
    complete_calls = [c for c in provider.calls if c.kind == "complete"]
    assert not complete_calls


def test_batch_education_contextual_short_circuits(tmp_path):
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path / "kb")
    claim = Claim(
        section="Education",
        entry_heading="VIT Chennai",
        bullet_text="B.Tech Computer Science, CGPA 9.1",
        claim_type="contextual",
        value="B.Tech Computer Science, CGPA 9.1",
        snippet="B.Tech Computer Science, CGPA 9.1",
        section_type="education",
    )

    results = verify_bullet_claims([claim], kb, provider)

    assert results[0].verdict == "plausible"
    assert not results[0].llm_used
    assert not provider.calls  # no embed, no complete


def test_batch_bad_json_falls_back_plausible(tmp_path):
    provider = FakeProvider(responses=["not json at all {{{"])
    kb = _kb_with_artifacts(tmp_path, provider)

    results = verify_bullet_claims(
        _claims_same_bullet(), kb, provider, distance_threshold=2.0
    )

    assert all(r.verdict == "plausible" for r in results)


def test_batch_missing_index_falls_back_plausible(tmp_path):
    # Model only answers claims 1 and 3, skips 2
    response = json.dumps(
        {
            "verdicts": [
                {"index": 1, "verdict": "verified", "explanation": "ok"},
                {"index": 3, "verdict": "unsupported", "explanation": "no"},
            ]
        }
    )
    provider = FakeProvider(responses=[response])
    kb = _kb_with_artifacts(tmp_path, provider)

    results = verify_bullet_claims(
        _claims_same_bullet(), kb, provider, distance_threshold=2.0
    )

    assert results[0].verdict == "verified"
    assert results[1].verdict == "plausible"
    assert results[2].verdict == "unsupported"


def test_batch_invalid_verdict_coerced_to_unsupported(tmp_path):
    provider = FakeProvider(
        responses=[_batch_response(["definitely", "verified", "verified"])]
    )
    kb = _kb_with_artifacts(tmp_path, provider)

    results = verify_bullet_claims(
        _claims_same_bullet(), kb, provider, distance_threshold=2.0
    )

    assert results[0].verdict == "unsupported"


def test_batch_skills_uses_skills_prompt(tmp_path):
    provider = FakeProvider(responses=[_batch_response(["verified"])])
    kb = _kb_with_artifacts(tmp_path, provider)
    claim = Claim(
        section="Technical Skills",
        entry_heading="Languages",
        bullet_text="Python, FastAPI, Docker",
        claim_type="technology",
        value="FastAPI",
        snippet="Python, FastAPI, Docker",
        section_type="skills",
    )

    verify_bullet_claims([claim], kb, provider, distance_threshold=2.0)

    complete_calls = [c for c in provider.calls if c.kind == "complete"]
    assert "skills verifier" in complete_calls[0].system


def test_batch_one_embed_per_bullet(tmp_path):
    provider = FakeProvider(
        responses=[_batch_response(["verified", "verified", "verified"])]
    )
    kb = _kb_with_artifacts(tmp_path, provider)
    provider.calls.clear()  # drop the ingest-time embed calls

    verify_bullet_claims(_claims_same_bullet(), kb, provider, distance_threshold=2.0)

    embed_calls = [c for c in provider.calls if c.kind == "embed"]
    assert len(embed_calls) == 1  # one search for the whole bullet


def test_group_claims_by_bullet_preserves_order():
    claims = _claims_same_bullet()
    other = Claim(
        section="Projects",
        entry_heading="Receipts",
        bullet_text="Different bullet.",
        claim_type="technology",
        value="Python",
        snippet="Different bullet.",
        section_type="project",
    )
    groups = group_claims_by_bullet([claims[0], other, claims[1], claims[2]])

    assert len(groups) == 2
    assert len(groups[0]) == 3  # same-bullet claims regrouped together
    assert groups[1] == [other]


def test_verify_claims_batch_flag(tmp_path):
    provider = FakeProvider(
        responses=[_batch_response(["verified", "verified", "verified"])]
    )
    kb = _kb_with_artifacts(tmp_path, provider)

    results = verify_claims(
        _claims_same_bullet(), kb, provider, distance_threshold=2.0, batch=True
    )

    complete_calls = [c for c in provider.calls if c.kind == "complete"]
    assert len(complete_calls) == 1
    assert len(results) == 3


def test_verify_claims_unbatched_unchanged(tmp_path):
    single = json.dumps({"verdict": "verified", "explanation": "ok", "cited_ids": []})
    provider = FakeProvider(responses=[single, single, single])
    kb = _kb_with_artifacts(tmp_path, provider)

    results = verify_claims(
        _claims_same_bullet(), kb, provider, distance_threshold=2.0, batch=False
    )

    complete_calls = [c for c in provider.calls if c.kind == "complete"]
    assert len(complete_calls) == 3
    assert len(results) == 3
