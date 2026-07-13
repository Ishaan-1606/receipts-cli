"""Grounded rewriting tests — mined facts and JD keywords reach the prompt."""

from __future__ import annotations

import json

from receipts.llm.fake_provider import FakeProvider
from receipts.resume.claim_extractor import Claim
from receipts.verify.rewriter import rewrite_bullet, rewrite_weak_bullets
from receipts.verify.verifier import VerificationResult


def _result(bullet: str, verdict: str = "unsupported") -> VerificationResult:
    claim = Claim(
        section="Projects",
        entry_heading="X",
        bullet_text=bullet,
        claim_type="numeric",
        value="15+",
        snippet=bullet,
        section_type="project",
    )
    return VerificationResult(claim=claim, verdict=verdict, explanation="e")


_OK = json.dumps({"rewritten": "Built 22 routes.", "explanation": "grounded"})


def test_grounded_facts_reach_system_prompt():
    provider = FakeProvider(responses=[_OK])
    bullet = "Built 15+ modules."

    rewrite_bullet(
        bullet,
        [_result(bullet)],
        provider,
        grounded_facts="- 22 api route definitions (e.g. routes/journal.py)",
    )

    call = provider.calls[0]
    assert "PROVABLE FACTS" in call.system
    assert "22 api route definitions" in call.system


def test_addable_keywords_reach_system_prompt():
    provider = FakeProvider(responses=[_OK])
    bullet = "Built 15+ modules."

    rewrite_bullet(
        bullet,
        [_result(bullet)],
        provider,
        addable_keywords=["Docker", "Nginx"],
    )

    call = provider.calls[0]
    assert "CODE-SUPPORTED KEYWORDS" in call.system
    assert "Docker, Nginx" in call.system


def test_no_grounding_keeps_original_prompt():
    provider = FakeProvider(responses=[_OK])
    bullet = "Built 15+ modules."

    rewrite_bullet(bullet, [_result(bullet)], provider)

    call = provider.calls[0]
    assert "PROVABLE FACTS" not in call.system
    assert "CODE-SUPPORTED KEYWORDS" not in call.system


def test_all_verified_skips_llm_even_with_grounding():
    provider = FakeProvider()
    bullet = "Built things."

    result = rewrite_bullet(
        bullet,
        [_result(bullet, verdict="verified")],
        provider,
        grounded_facts="- 22 api routes",
    )

    assert result.rewritten == bullet
    assert not provider.calls


def test_extra_constraint_forces_llm_call_and_appears():
    provider = FakeProvider(responses=[_OK])
    bullet = "Built things."

    rewrite_bullet(
        bullet,
        [_result(bullet, verdict="verified")],
        provider,
        extra_constraint="Keep at least one number.",
    )

    call = provider.calls[0]
    assert "ADDITIONAL CONSTRAINT" in call.system
    assert "Keep at least one number." in call.system


def test_rewrite_weak_bullets_passes_grounding_through():
    provider = FakeProvider(responses=[_OK])
    bullet = "Built 15+ modules."

    rewrite_weak_bullets(
        [_result(bullet)],
        provider,
        grounded_facts="- 7 database models",
        addable_keywords=["PostgreSQL"],
    )

    call = provider.calls[0]
    assert "7 database models" in call.system
    assert "PostgreSQL" in call.system
