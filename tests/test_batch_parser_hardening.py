"""Batch verdict parser hardening — accept lite-model response shapes."""

from __future__ import annotations

from receipts.resume.claim_extractor import Claim
from receipts.verify.verifier import _parse_batch_verdicts


def _claims(n: int = 3) -> list[Claim]:
    return [
        Claim(
            section="Projects",
            entry_heading="X",
            bullet_text="Built things.",
            claim_type="technology",
            value=f"Tech{i}",
            snippet="s",
            section_type="project",
        )
        for i in range(1, n + 1)
    ]


def test_canonical_shape():
    text = '{"verdicts": [{"index": 1, "verdict": "verified", "explanation": "a"}]}'
    out = _parse_batch_verdicts(text, _claims(1))
    assert out[1] == ("verified", "a")


def test_markdown_fenced():
    text = (
        '```json\n{"verdicts": [{"index": 1, "verdict": "unsupported",'
        ' "explanation": "x"}]}\n```'
    )
    out = _parse_batch_verdicts(text, _claims(1))
    assert out[1][0] == "unsupported"


def test_string_indices():
    text = '{"verdicts": [{"index": "2", "verdict": "plausible", "explanation": "b"}]}'
    out = _parse_batch_verdicts(text, _claims(3))
    assert out[2][0] == "plausible"


def test_missing_index_uses_position():
    text = (
        '{"verdicts": ['
        '{"verdict": "verified", "explanation": "first"},'
        '{"verdict": "unsupported", "explanation": "second"}]}'
    )
    out = _parse_batch_verdicts(text, _claims(2))
    assert out[1][0] == "verified"
    assert out[2][0] == "unsupported"


def test_claim_value_key_instead_of_index():
    text = (
        '{"verdicts": ['
        '{"claim": "Tech2", "verdict": "verified", "explanation": "by name"}]}'
    )
    out = _parse_batch_verdicts(text, _claims(3))
    assert out[2] == ("verified", "by name")


def test_top_level_list():
    text = '[{"index": 1, "verdict": "plausible", "explanation": "l"}]'
    out = _parse_batch_verdicts(text, _claims(1))
    assert out[1][0] == "plausible"


def test_single_object_for_single_claim():
    text = '{"verdict": "verified", "explanation": "solo"}'
    out = _parse_batch_verdicts(text, _claims(1))
    assert out[1] == ("verified", "solo")


def test_dict_of_indices():
    text = (
        '{"verdicts": {"1": {"verdict": "verified", "explanation": "d"},'
        ' "2": "unsupported"}}'
    )
    out = _parse_batch_verdicts(text, _claims(2))
    assert out[1] == ("verified", "d")
    assert out[2] == ("unsupported", "")


def test_invalid_verdict_coerced_to_unsupported():
    text = '{"verdicts": [{"index": 1, "verdict": "definitely!!", "explanation": ""}]}'
    out = _parse_batch_verdicts(text, _claims(1))
    assert out[1][0] == "unsupported"


def test_garbage_returns_empty():
    assert _parse_batch_verdicts("no json here at all", _claims(2)) == {}
    assert _parse_batch_verdicts("", _claims(2)) == {}


def test_unrelated_dict_returns_empty():
    assert _parse_batch_verdicts('{"hello": "world"}', _claims(2)) == {}
