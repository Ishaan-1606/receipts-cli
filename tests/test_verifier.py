"""Verifier tests — verify claims against a KB with canned LLM responses."""

from __future__ import annotations

import json

from receipts.ingest.artifact_extractor import Artifact
from receipts.llm.fake_provider import FakeProvider
from receipts.resume.claim_extractor import Claim
from receipts.verify.kb import KnowledgeBase
from receipts.verify.verifier import verify_claim, verify_claims


def _kb_with_artifacts(tmp_path, provider):
    """Populate a KB with two sample artifacts and return it."""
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
        Artifact(
            rel_path="app/db.py",
            language="python",
            kind="function",
            name="get_engine",
            start_line=1,
            end_line=8,
            code="from sqlalchemy import create_engine\ndef get_engine():\n    return create_engine('postgresql://...')",
            token_estimate=20,
        ),
    ]
    kb.add_artifacts(artifacts, provider)
    return kb


def _claim(
    value="FastAPI",
    claim_type="technology",
    snippet="Built with FastAPI",
    section_type="project",
):
    return Claim(
        section="Experience",
        entry_heading="Engineer at Acme",
        bullet_text=f"Built 12 microservices with {value}.",
        claim_type=claim_type,
        value=value,
        snippet=snippet,
        section_type=section_type,
    )


def test_unsupported_when_no_evidence(tmp_path):
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path / "kb")
    claim = _claim()

    result = verify_claim(claim, kb, provider)

    assert result.verdict == "unsupported"
    assert not result.llm_used
    assert result.evidence == []


def test_llm_called_when_evidence_found(tmp_path):
    llm_response = json.dumps(
        {
            "verdict": "verified",
            "explanation": "FastAPI is imported in app/api.py.",
            "cited_ids": ["abc123"],
        }
    )
    provider = FakeProvider(responses=[llm_response])
    kb = _kb_with_artifacts(tmp_path, provider)
    claim = _claim()

    result = verify_claim(claim, kb, provider, distance_threshold=2.0)

    assert result.verdict == "verified"
    assert result.llm_used
    assert len(result.evidence) > 0
    assert result.completion is not None


def test_llm_verdict_unsupported_preserved(tmp_path):
    llm_response = json.dumps(
        {
            "verdict": "unsupported",
            "explanation": "The code imports FastAPI but doesn't prove the count.",
            "cited_ids": [],
        }
    )
    provider = FakeProvider(responses=[llm_response])
    kb = _kb_with_artifacts(tmp_path, provider)
    claim = _claim(value="12 microservices", claim_type="numeric")

    result = verify_claim(claim, kb, provider, distance_threshold=2.0)

    assert result.verdict == "unsupported"
    assert result.llm_used


def test_bad_json_defaults_to_plausible(tmp_path):
    provider = FakeProvider(responses=["not valid json {{{"])
    kb = _kb_with_artifacts(tmp_path, provider)
    claim = _claim()

    result = verify_claim(claim, kb, provider, distance_threshold=2.0)

    assert result.verdict == "plausible"
    assert result.llm_used


def test_invalid_verdict_defaults_to_unsupported(tmp_path):
    llm_response = json.dumps({"verdict": "maybe", "explanation": "idk"})
    provider = FakeProvider(responses=[llm_response])
    kb = _kb_with_artifacts(tmp_path, provider)
    claim = _claim()

    result = verify_claim(claim, kb, provider, distance_threshold=2.0)

    assert result.verdict == "unsupported"


def test_verify_claims_batch(tmp_path):
    responses = [
        json.dumps({"verdict": "verified", "explanation": "ok"}),
        json.dumps({"verdict": "plausible", "explanation": "maybe"}),
    ]
    provider = FakeProvider(responses=responses)
    kb = _kb_with_artifacts(tmp_path, provider)
    claims = [_claim(), _claim(value="PostgreSQL")]

    results = verify_claims(claims, kb, provider, distance_threshold=2.0)

    assert len(results) == 2
    assert results[0].verdict == "verified"
    assert results[1].verdict == "plausible"


def test_distance_threshold_filters_evidence(tmp_path):
    provider = FakeProvider()
    kb = _kb_with_artifacts(tmp_path, provider)
    claim = _claim()

    result = verify_claim(claim, kb, provider, distance_threshold=0.0)

    assert result.verdict == "unsupported"
    assert not result.llm_used


def test_explanation_present_without_llm(tmp_path):
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path / "kb")
    claim = _claim()

    result = verify_claim(claim, kb, provider)

    assert "No relevant code evidence" in result.explanation


# --- Phase 8: section-aware verification --------------------------------


def test_education_contextual_always_plausible(tmp_path):
    """Education contextual claims get plausible without touching the LLM."""
    provider = FakeProvider()
    kb = _kb_with_artifacts(tmp_path, provider)
    claim = Claim(
        section="Education",
        entry_heading="VIT Chennai",
        bullet_text="CGPA: 9.11",
        claim_type="contextual",
        value="CGPA: 9.11",
        snippet="CGPA: 9.11",
        section_type="education",
    )

    result = verify_claim(claim, kb, provider)

    assert result.verdict == "plausible"
    assert not result.llm_used
    assert "no code verification" in result.explanation.lower()


def test_certification_contextual_always_plausible(tmp_path):
    provider = FakeProvider()
    kb = _kb_with_artifacts(tmp_path, provider)
    claim = Claim(
        section="Certifications",
        entry_heading="GitHub Copilot",
        bullet_text="GitHub Copilot Certification (GH-300)",
        claim_type="contextual",
        value="GitHub Copilot Certification (GH-300)",
        snippet="GitHub Copilot Certification (GH-300)",
        section_type="other",
    )

    result = verify_claim(claim, kb, provider)

    assert result.verdict == "plausible"
    assert not result.llm_used


def test_experience_contextual_plausible_without_evidence(tmp_path):
    """Work experience contextual claims are plausible when no code evidence."""
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path / "kb")
    claim = Claim(
        section="Experience",
        entry_heading="Engineer at Acme",
        bullet_text="Led a team of 5 engineers to deliver a product on time.",
        claim_type="contextual",
        value="Led a team of 5 engineers",
        snippet="Led a team of 5 engineers to deliver a product on time.",
        section_type="experience",
    )

    result = verify_claim(claim, kb, provider)

    assert result.verdict == "plausible"
    assert not result.llm_used
    assert "no codebase provided" in result.explanation.lower()


def test_skills_tech_uses_skills_system_prompt(tmp_path):
    """Skills section tech claims use the skills-specific system prompt."""
    llm_response = json.dumps(
        {"verdict": "verified", "explanation": "Python is used throughout."}
    )
    provider = FakeProvider(responses=[llm_response])
    kb = _kb_with_artifacts(tmp_path, provider)
    claim = Claim(
        section="Skills",
        entry_heading="",
        bullet_text="Languages: Python, TypeScript",
        claim_type="technology",
        value="Python",
        snippet="Languages: Python, TypeScript",
        section_type="skills",
    )

    result = verify_claim(claim, kb, provider, distance_threshold=2.0)

    assert result.verdict == "verified"
    assert result.llm_used


def test_project_claims_unchanged_behavior(tmp_path):
    """Project section claims still use the original verification flow."""
    provider = FakeProvider()
    kb = KnowledgeBase(tmp_path / "kb")
    claim = _claim(section_type="project")

    result = verify_claim(claim, kb, provider)

    assert result.verdict == "unsupported"
    assert not result.llm_used


class _PoisonedKB:
    """Fails the test if verification ever retrieves from it."""

    def search(self, *args, **kwargs):
        raise AssertionError("education/cert contextual claims must never hit the KB")

    def count(self):
        return 100_000  # a huge corpus must not change the short-circuit


def test_education_short_circuits_before_retrieval_at_any_scale():
    """Phase 18D: non-code sections stay honest no matter how big the KB is.

    The plausible short-circuit must fire BEFORE any retrieval — a larger
    corpus can never fabricate evidence for education/certification claims.
    """
    provider = FakeProvider()
    claim = Claim(
        section="Education",
        entry_heading="VIT Chennai",
        bullet_text="B.Tech Computer Science | CGPA: 9.1",
        claim_type="contextual",
        value="B.Tech Computer Science | CGPA: 9.1",
        snippet="B.Tech Computer Science | CGPA: 9.1",
        section_type="education",
    )

    result = verify_claim(claim, _PoisonedKB(), provider)

    assert result.verdict == "plausible"
    assert not result.llm_used
    assert result.evidence == []
    # And no LLM call happened either — plausible must cost zero tokens.
    assert not [c for c in provider.calls if c.kind == "complete"]
