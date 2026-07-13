"""Score-aware rewrite optimizer tests — honesty always wins over score."""

from __future__ import annotations

import json

from receipts.llm.fake_provider import FakeProvider
from receipts.resume.claim_extractor import Claim
from receipts.rewrite.optimizer import (
    check_regressions,
    group_results_by_bullet,
    optimize_rewrites,
)
from receipts.verify.rewriter import RewriteResult
from receipts.verify.verifier import VerificationResult


def _rw(original: str, rewritten: str) -> RewriteResult:
    return RewriteResult(original=original, rewritten=rewritten, explanation="t")


def _result(bullet: str) -> VerificationResult:
    claim = Claim(
        section="Projects",
        entry_heading="X",
        bullet_text=bullet,
        claim_type="numeric",
        value="12",
        snippet=bullet,
        section_type="project",
    )
    return VerificationResult(
        claim=claim, verdict="unsupported", explanation="no evidence"
    )


# --- check_regressions ------------------------------------------------------


def test_no_regression_when_unchanged():
    rw = _rw("Built 12 services.", "Built 12 services.")
    assert check_regressions(rw) == []


def test_detects_lost_quantification():
    rw = _rw(
        "Architected 12 microservices with FastAPI.",
        "Architected several microservices with FastAPI.",
    )
    assert "quantification" in check_regressions(rw)


def test_detects_lost_action_verb():
    rw = _rw(
        "Architected 12 microservices, cutting errors.",
        "Was responsible for 12 microservices.",
    )
    assert "action_verbs" in check_regressions(rw)


def test_no_regression_when_number_kept():
    rw = _rw(
        "Built 12 services with 40% fewer errors.",
        "Built 22 API routes with FastAPI.",
    )
    assert "quantification" not in check_regressions(rw)


def test_no_quant_regression_when_original_had_no_number():
    rw = _rw(
        "Deployed containerized services with Docker.",
        "Deployed services using containers.",
    )
    assert "quantification" not in check_regressions(rw)


# --- optimize_rewrites ------------------------------------------------------


def test_clean_rewrites_pass_through_without_llm_calls():
    provider = FakeProvider()
    rw = _rw("Built 12 services.", "Built 22 API routes.")

    optimized = optimize_rewrites([rw], {}, provider)

    assert len(optimized) == 1
    assert not optimized[0].retried
    assert optimized[0].result is rw
    assert not provider.calls


def test_regressed_rewrite_retried_and_fixed():
    bullet = "Architected 12 microservices with FastAPI."
    fixed_json = json.dumps(
        {
            "rewritten": "Architected 22 API routes with FastAPI.",
            "explanation": "used provable route count",
        }
    )
    provider = FakeProvider(responses=[fixed_json])
    regressed = _rw(bullet, "Architected microservices with FastAPI.")
    by_bullet = group_results_by_bullet([_result(bullet)])

    optimized = optimize_rewrites(
        [regressed],
        by_bullet,
        provider,
        grounded_facts="- 22 api route definitions",
    )

    out = optimized[0]
    assert out.retried
    assert out.retry_fixed
    assert "22 API routes" in out.result.rewritten


def test_retry_that_still_regresses_keeps_first_honest_rewrite():
    bullet = "Architected 12 microservices with FastAPI."
    still_bad = json.dumps(
        {
            "rewritten": "Architected some microservices with FastAPI.",
            "explanation": "still vague",
        }
    )
    provider = FakeProvider(responses=[still_bad])
    regressed = _rw(bullet, "Architected microservices with FastAPI.")
    by_bullet = group_results_by_bullet([_result(bullet)])

    optimized = optimize_rewrites([regressed], by_bullet, provider)

    out = optimized[0]
    assert out.retried
    assert not out.retry_fixed
    assert out.result is regressed  # honest first attempt kept


def test_retry_prompt_contains_constraint_and_facts():
    bullet = "Architected 12 microservices."
    provider = FakeProvider(
        responses=[
            json.dumps({"rewritten": "Architected 22 routes.", "explanation": ""})
        ]
    )
    regressed = _rw(bullet, "Architected microservices.")
    by_bullet = group_results_by_bullet([_result(bullet)])

    optimize_rewrites(
        [regressed],
        by_bullet,
        provider,
        grounded_facts="- 22 api route definitions",
    )

    call = provider.calls[0]
    assert "regressed" in call.system
    assert "22 api route definitions" in call.system
    assert "Honesty rules still apply" in call.system


def test_group_results_by_bullet():
    r1 = _result("bullet one")
    r2 = _result("bullet one")
    r3 = _result("bullet two")

    grouped = group_results_by_bullet([r1, r2, r3])

    assert len(grouped) == 2
    assert len(grouped["bullet one"]) == 2
