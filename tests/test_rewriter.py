"""Rewriter tests — honest bullet rewrites based on verification results."""

from __future__ import annotations

import json

from receipts.llm.fake_provider import FakeProvider
from receipts.resume.claim_extractor import Claim
from receipts.verify.rewriter import rewrite_bullet, rewrite_weak_bullets
from receipts.verify.verifier import VerificationResult


def _claim(value="FastAPI", claim_type="technology"):
    return Claim(
        section="Experience",
        entry_heading="Engineer at Acme",
        bullet_text="Built 12 microservices with FastAPI.",
        claim_type=claim_type,
        value=value,
        snippet="Built 12 microservices with FastAPI",
    )


def _vr(claim=None, verdict="verified", explanation="ok", evidence=None):
    return VerificationResult(
        claim=claim or _claim(),
        verdict=verdict,
        explanation=explanation,
        evidence=evidence or [],
        llm_used=verdict != "unsupported",
    )


def test_all_verified_returns_original():
    provider = FakeProvider()
    results = [_vr(verdict="verified"), _vr(verdict="verified")]

    rw = rewrite_bullet("Built 12 microservices with FastAPI.", results, provider)

    assert rw.rewritten == rw.original
    assert "no changes" in rw.explanation.lower()
    assert rw.completion is None


def test_weak_bullet_calls_llm():
    response = json.dumps(
        {
            "rewritten": "Built microservices with FastAPI.",
            "explanation": "Removed unverifiable count.",
        }
    )
    provider = FakeProvider(responses=[response])
    results = [
        _vr(verdict="verified"),
        _vr(
            claim=_claim(value="12 microservices", claim_type="numeric"),
            verdict="unsupported",
        ),
    ]

    rw = rewrite_bullet("Built 12 microservices with FastAPI.", results, provider)

    assert rw.rewritten == "Built microservices with FastAPI."
    assert rw.completion is not None


def test_bad_json_returns_original():
    provider = FakeProvider(responses=["not json"])
    results = [_vr(verdict="unsupported")]

    rw = rewrite_bullet("Built 12 microservices with FastAPI.", results, provider)

    assert rw.rewritten == "Built 12 microservices with FastAPI."
    assert "Could not parse" in rw.explanation


def test_rewrite_weak_bullets_skips_verified():
    response = json.dumps(
        {
            "rewritten": "Built services with FastAPI.",
            "explanation": "Softened.",
        }
    )
    provider = FakeProvider(responses=[response])

    bullet_a = "Built 12 microservices with FastAPI."
    bullet_b = "Deployed on Docker."

    claim_a = Claim(
        section="Exp",
        entry_heading="Eng",
        bullet_text=bullet_a,
        claim_type="numeric",
        value="12 microservices",
        snippet=bullet_a,
    )
    claim_b = Claim(
        section="Exp",
        entry_heading="Eng",
        bullet_text=bullet_b,
        claim_type="technology",
        value="Docker",
        snippet=bullet_b,
    )

    results = [
        VerificationResult(
            claim=claim_a,
            verdict="unsupported",
            explanation="no evidence",
            llm_used=False,
        ),
        VerificationResult(
            claim=claim_b,
            verdict="verified",
            explanation="ok",
            llm_used=True,
        ),
    ]

    rewrites = rewrite_weak_bullets(results, provider)

    assert len(rewrites) == 1
    assert rewrites[0].original == bullet_a


def test_rewrite_groups_by_bullet():
    response = json.dumps({"rewritten": "Built services.", "explanation": "Grouped."})
    provider = FakeProvider(responses=[response])

    bullet = "Built 12 microservices with FastAPI."
    claim_num = Claim(
        section="Exp",
        entry_heading="Eng",
        bullet_text=bullet,
        claim_type="numeric",
        value="12",
        snippet=bullet,
    )
    claim_tech = Claim(
        section="Exp",
        entry_heading="Eng",
        bullet_text=bullet,
        claim_type="technology",
        value="FastAPI",
        snippet=bullet,
    )

    results = [
        VerificationResult(
            claim=claim_num,
            verdict="unsupported",
            explanation="no evidence",
            llm_used=False,
        ),
        VerificationResult(
            claim=claim_tech,
            verdict="verified",
            explanation="ok",
            llm_used=True,
        ),
    ]

    rewrites = rewrite_weak_bullets(results, provider)

    assert len(rewrites) == 1
    complete_calls = [c for c in provider.calls if c.kind == "complete"]
    assert len(complete_calls) == 1
