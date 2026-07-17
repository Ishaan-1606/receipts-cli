"""Dossier tests — the night-before study document, built offline."""

from __future__ import annotations

import json

from receipts.llm.fake_provider import FakeProvider
from receipts.prep.dossier import build_dossier, render_markdown
from receipts.prep.readiness import WeakSpot
from receipts.resume.claim_extractor import Claim
from receipts.verify.kb import SearchResult
from receipts.verify.verifier import VerificationResult


def _claim(bullet: str, value: str = "FastAPI", section: str = "Projects") -> Claim:
    return Claim(
        section=section,
        entry_heading="One More Light",
        bullet_text=bullet,
        claim_type="technology",
        value=value,
        snippet=bullet,
        section_type="project",
    )


def _evidence() -> SearchResult:
    return SearchResult(
        artifact_id="abc",
        rel_path="backend/app/main.py",
        kind="function",
        name="create_app",
        language="python",
        start_line=10,
        end_line=42,
        code="from fastapi import FastAPI",
        distance=0.2,
    )


def _result(bullet: str, verdict: str = "verified", value: str = "FastAPI"):
    return VerificationResult(
        claim=_claim(bullet, value),
        verdict=verdict,
        explanation="found in code",
        evidence=[_evidence()],
        llm_used=True,
    )


_COACH_JSON = json.dumps(
    {
        "questions": [
            "How did you structure the FastAPI routers?",
            "Why FastAPI over Flask?",
        ],
        "model_answers": [
            "I used APIRouter per domain, mounted in main.py.",
            "FastAPI gives async support and Pydantic validation out of the box.",
        ],
    }
)


def test_build_dossier_one_call_per_bullet():
    provider = FakeProvider(responses=[_COACH_JSON, _COACH_JSON])
    results = [
        _result("Built the backend with FastAPI."),
        _result("Built the backend with FastAPI.", value="PostgreSQL"),
        _result("Deployed with Docker."),
    ]

    entries = build_dossier(results, provider)

    complete_calls = [c for c in provider.calls if c.kind == "complete"]
    assert len(complete_calls) == 2  # two distinct bullets
    assert len(entries) == 2
    assert entries[0].questions == [
        "How did you structure the FastAPI routers?",
        "Why FastAPI over Flask?",
    ]
    # One grounded answer per question, aligned by index.
    assert len(entries[0].model_answers) == len(entries[0].questions)
    assert "APIRouter" in entries[0].model_answers[0]


def test_entry_carries_worst_verdict():
    provider = FakeProvider(responses=[_COACH_JSON])
    results = [
        _result("Bullet A.", verdict="verified"),
        _result("Bullet A.", verdict="unsupported", value="Kotlin"),
    ]

    entries = build_dossier(results, provider)

    assert entries[0].verdict == "unsupported"
    assert len(entries[0].claim_notes) == 2


def test_evidence_deduplicated():
    provider = FakeProvider(responses=[_COACH_JSON])
    results = [
        _result("Bullet A."),
        _result("Bullet A.", value="PostgreSQL"),  # same evidence chunk
    ]

    entries = build_dossier(results, provider)

    assert len(entries[0].evidence) == 1
    assert entries[0].evidence[0].rel_path == "backend/app/main.py"


def test_weak_spot_attached():
    provider = FakeProvider(responses=[_COACH_JSON])
    results = [_result("Bullet A.")]
    spots = [
        WeakSpot(
            bullet_text="Bullet A.",
            section="Projects",
            question="What broke?",
            assessment="Answer was vague about failure handling.",
            timestamp=1.0,
        )
    ]

    entries = build_dossier(results, provider, weak_spots=spots)

    assert "vague about failure handling" in entries[0].weak_note


def test_unparseable_coach_response_degrades_gracefully():
    provider = FakeProvider(responses=["not json {{{"])
    entries = build_dossier([_result("Bullet A.")], provider)

    assert entries[0].questions == []
    assert entries[0].model_answers == []
    # The entry still exists with verdict + evidence — assembly data survives.
    assert entries[0].verdict == "verified"
    assert entries[0].evidence


def test_render_markdown_structure():
    provider = FakeProvider(responses=[_COACH_JSON, _COACH_JSON])
    results = [
        _result("Strong bullet.", verdict="verified"),
        _result("Weak bullet.", verdict="unsupported", value="Kotlin"),
    ]
    entries = build_dossier(results, provider)

    doc = render_markdown(
        entries,
        resume_name="ISHAAN SHARMA",
        source_name="one-more-light",
        generated="2026-07-13",
    )

    assert "# Interview Defense Dossier — ISHAAN SHARMA" in doc
    assert "one-more-light" in doc
    assert "[UNSUPPORTED] Weak bullet." in doc
    assert "[VERIFIED] Strong bullet." in doc
    assert "backend/app/main.py" in doc
    assert "How did you structure the FastAPI routers?" in doc
    assert "APIRouter" in doc
    # Unsupported sorts before verified within the section
    assert doc.index("[UNSUPPORTED]") < doc.index("[VERIFIED]")


def test_render_markdown_includes_weak_note():
    provider = FakeProvider(responses=[_COACH_JSON])
    spots = [
        WeakSpot(
            bullet_text="Bullet A.",
            section="Projects",
            question="Q?",
            assessment="Fumbled the numbers.",
            timestamp=1.0,
        )
    ]
    entries = build_dossier([_result("Bullet A.")], provider, weak_spots=spots)

    doc = render_markdown(
        entries, resume_name="X", source_name="src", generated="2026-07-13"
    )

    assert "Drill this:" in doc
    assert "Fumbled the numbers." in doc


def test_progress_callback_fires():
    provider = FakeProvider(responses=[_COACH_JSON, _COACH_JSON])
    results = [_result("A."), _result("B.")]
    ticks: list[tuple[int, int]] = []

    build_dossier(
        results, provider, on_progress=lambda done, total: ticks.append((done, total))
    )

    assert ticks == [(1, 2), (2, 2)]
