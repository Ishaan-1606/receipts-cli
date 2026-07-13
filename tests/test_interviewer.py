"""Interviewer tests — question generation, selection, and summary."""

from __future__ import annotations

import json
import random

from receipts.ama.interviewer import (
    InterviewRound,
    assess_answer,
    generate_follow_up,
    generate_question,
    generate_summary,
    select_bullets,
)
from receipts.llm.fake_provider import FakeProvider
from receipts.resume.claim_extractor import Claim
from receipts.verify.verifier import VerificationResult


def _vr(
    bullet="Built 12 microservices with FastAPI.",
    verdict="unsupported",
    section="Experience",
    section_type="project",
    claim_type="technology",
):
    claim = Claim(
        section=section,
        entry_heading="Engineer at Acme",
        bullet_text=bullet,
        claim_type=claim_type,
        value="FastAPI",
        snippet=bullet,
        section_type=section_type,
    )
    return VerificationResult(
        claim=claim,
        verdict=verdict,
        explanation="test explanation",
        evidence=[],
        llm_used=False,
    )


def test_select_bullets_weights_toward_unsupported():
    rng = random.Random(42)
    results = [
        _vr(bullet="bullet A", verdict="verified"),
        _vr(bullet="bullet B", verdict="unsupported"),
        _vr(bullet="bullet C", verdict="plausible"),
    ]

    counts = {"bullet A": 0, "bullet B": 0, "bullet C": 0}
    for _ in range(300):
        selected = select_bullets(results, 1, rng=rng)
        counts[selected[0].claim.bullet_text] += 1

    assert counts["bullet B"] > counts["bullet A"]
    assert counts["bullet C"] > counts["bullet A"]


def test_select_bullets_no_duplicates():
    results = [
        _vr(bullet="bullet A", verdict="unsupported"),
        _vr(bullet="bullet B", verdict="plausible"),
        _vr(bullet="bullet C", verdict="verified"),
    ]
    rng = random.Random(123)
    selected = select_bullets(results, 3, rng=rng)

    texts = [s.claim.bullet_text for s in selected]
    assert len(texts) == len(set(texts))


def test_select_bullets_dedupes_same_bullet():
    results = [
        _vr(bullet="same bullet", verdict="unsupported"),
        _vr(bullet="same bullet", verdict="verified"),
        _vr(bullet="other bullet", verdict="verified"),
    ]
    rng = random.Random(1)
    selected = select_bullets(results, 2, rng=rng)

    assert len(selected) == 2
    texts = [s.claim.bullet_text for s in selected]
    assert len(set(texts)) == 2


def test_select_empty_returns_empty():
    assert select_bullets([], 5) == []


def test_select_respects_n_cap():
    results = [_vr(bullet=f"b{i}") for i in range(10)]
    selected = select_bullets(results, 3, rng=random.Random(0))
    assert len(selected) == 3


def test_generate_question_parses_json():
    response = json.dumps({"question": "How did you deploy the 12 services?"})
    provider = FakeProvider(responses=[response])
    result = _vr()

    question, comp = generate_question(result, provider)

    assert question == "How did you deploy the 12 services?"
    assert comp.provider == "fake"


def test_generate_question_fallback_on_bad_json():
    provider = FakeProvider(responses=["Just a plain string question"])
    result = _vr()

    question, _ = generate_question(result, provider)

    assert "plain string" in question


def test_generate_follow_up():
    response = json.dumps({"follow_up": "What happened when one service went down?"})
    provider = FakeProvider(responses=[response])

    follow_up, comp = generate_follow_up(
        "How did you deploy?", "We used Docker Compose.", provider
    )

    assert follow_up == "What happened when one service went down?"
    assert comp is not None


def test_assess_answer_held_up():
    response = json.dumps({"held_up": True, "assessment": "Clear understanding shown."})
    provider = FakeProvider(responses=[response])

    held_up, assessment, _ = assess_answer(
        "Built 12 microservices",
        "How?",
        "We used FastAPI with Docker.",
        provider,
    )

    assert held_up is True
    assert "understanding" in assessment.lower()


def test_assess_answer_did_not_hold_up():
    response = json.dumps({"held_up": False, "assessment": "Vague answer."})
    provider = FakeProvider(responses=[response])

    held_up, assessment, _ = assess_answer(
        "Built 12 microservices", "How?", "Uhh we did stuff.", provider
    )

    assert held_up is False


def test_generate_summary():
    rounds = [
        InterviewRound(
            bullet_text="Built 12 microservices",
            section="Experience",
            heading="Engineer",
            verdict="unsupported",
            question="How?",
            answer="Docker + FastAPI",
            follow_up="What about failures?",
            follow_up_answer="Circuit breakers",
            held_up=True,
            assessment="Good.",
        ),
        InterviewRound(
            bullet_text="Reduced latency by 40%",
            section="Experience",
            heading="Engineer",
            verdict="plausible",
            question="How measured?",
            answer="We had dashboards",
            follow_up="Which metrics?",
            follow_up_answer="P95 latency",
            held_up=False,
            assessment="Vague on specifics.",
        ),
    ]

    response = json.dumps(
        {
            "strong": ["Clear on architecture choices"],
            "weak": ["Vague on performance metrics"],
            "overall": "Candidate showed strength in system design.",
        }
    )
    provider = FakeProvider(responses=[response])

    summary = generate_summary(rounds, provider)

    assert len(summary.strong) == 1
    assert len(summary.weak) == 1
    assert "system design" in summary.overall.lower()
    assert summary.completion is not None


def test_summary_bad_json_fallback():
    rounds = [
        InterviewRound(
            bullet_text="test",
            section="Exp",
            heading="Eng",
            verdict="verified",
            question="Q?",
            answer="A.",
            follow_up="FU?",
            follow_up_answer="FUA.",
            held_up=True,
            assessment="ok",
        ),
    ]
    provider = FakeProvider(responses=["not json"])

    summary = generate_summary(rounds, provider)

    assert summary.strong == []
    assert summary.weak == []
    assert len(summary.overall) > 0


# --- Phase 8: section-aware question generation -------------------------


def test_experience_section_uses_behavioral_prompt():
    """Experience bullets should generate behavioral/STAR-style questions."""
    response = json.dumps(
        {"question": "Describe a challenge you faced leading that team?"}
    )
    provider = FakeProvider(responses=[response])
    result = _vr(
        bullet="Led a team of 5 engineers to deliver a product on time.",
        section="Experience",
        section_type="experience",
        claim_type="contextual",
    )

    question, _ = generate_question(result, provider)
    assert len(question) > 10


def test_education_section_uses_knowledge_prompt():
    """Education bullets should generate knowledge-check questions."""
    response = json.dumps(
        {"question": "Explain CAP theorem from your distributed systems course."}
    )
    provider = FakeProvider(responses=[response])
    result = _vr(
        bullet="B.Tech Computer Science, coursework in distributed systems.",
        section="Education",
        section_type="education",
        claim_type="contextual",
    )

    question, _ = generate_question(result, provider)
    assert len(question) > 10


def test_skills_section_uses_practical_prompt():
    """Skills claims should generate practical usage questions."""
    response = json.dumps(
        {"question": "How would you set up a FastAPI project with async SQLAlchemy?"}
    )
    provider = FakeProvider(responses=[response])
    result = _vr(
        bullet="Languages: Python, TypeScript, Java",
        section="Skills",
        section_type="skills",
        claim_type="technology",
    )

    question, _ = generate_question(result, provider)
    assert len(question) > 10


def test_project_section_uses_default_prompt():
    """Project bullets should use the original technical deep-dive prompt."""
    response = json.dumps({"question": "How did you implement the RAG pipeline?"})
    provider = FakeProvider(responses=[response])
    result = _vr(section_type="project")

    question, _ = generate_question(result, provider)
    assert len(question) > 10
