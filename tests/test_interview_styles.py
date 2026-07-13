"""Interview round preset tests — service/product/startup styles."""

from __future__ import annotations

import json

from receipts.ama.interviewer import (
    INTERVIEW_STYLES,
    generate_question,
)
from receipts.llm.fake_provider import FakeProvider
from receipts.resume.claim_extractor import Claim
from receipts.verify.verifier import VerificationResult

_Q = json.dumps({"question": "How does it work?"})


def _result(section_type: str = "project") -> VerificationResult:
    claim = Claim(
        section="Projects",
        entry_heading="X",
        bullet_text="Built 12 microservices with FastAPI.",
        claim_type="technology",
        value="FastAPI",
        snippet="s",
        section_type=section_type,
    )
    return VerificationResult(claim=claim, verdict="plausible", explanation="e")


def test_styles_registry():
    assert set(INTERVIEW_STYLES) == {"service", "product", "startup"}


def test_no_style_keeps_base_prompt():
    provider = FakeProvider(responses=[_Q])
    generate_question(_result(), provider)

    assert "ROUND STYLE" not in provider.calls[0].system


def test_service_style_in_prompt():
    provider = FakeProvider(responses=[_Q])
    generate_question(_result(), provider, style="service")

    system = provider.calls[0].system
    assert "ROUND STYLE — service company" in system
    assert "fundamentals" in system


def test_product_style_in_prompt():
    provider = FakeProvider(responses=[_Q])
    generate_question(_result(), provider, style="product")

    assert "trade-offs" in provider.calls[0].system


def test_startup_style_in_prompt():
    provider = FakeProvider(responses=[_Q])
    generate_question(_result(), provider, style="startup")

    assert "ownership" in provider.calls[0].system


def test_style_composes_with_section_prompt():
    provider = FakeProvider(responses=[_Q])
    generate_question(_result(section_type="experience"), provider, style="product")

    system = provider.calls[0].system
    assert "STAR" in system  # section-aware base survives
    assert "ROUND STYLE — product company" in system


def test_unknown_style_ignored():
    provider = FakeProvider(responses=[_Q])
    generate_question(_result(), provider, style="faang")

    assert "ROUND STYLE" not in provider.calls[0].system


def test_style_case_insensitive():
    provider = FakeProvider(responses=[_Q])
    generate_question(_result(), provider, style="  PRODUCT ")

    assert "ROUND STYLE — product company" in provider.calls[0].system
