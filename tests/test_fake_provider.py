"""Behavior specific to the FakeProvider test double itself."""

from __future__ import annotations

from receipts.llm.fake_provider import FakeProvider


def test_canned_responses_come_back_in_order() -> None:
    provider = FakeProvider(responses=["one", "two"])
    assert provider.complete("s", "u").text == "one"
    assert provider.complete("s", "u").text == "two"
    # Exhausted -> falls back to the fixed canned response.
    assert provider.complete("s", "u").text == "fake response"


def test_json_mode_fallback_is_valid_json_shaped() -> None:
    provider = FakeProvider()
    result = provider.complete("s", "u", json_mode=True)
    assert result.text.startswith("{")


def test_records_every_call_for_assertions() -> None:
    provider = FakeProvider()
    provider.complete("the system prompt", "the user prompt", json_mode=True)
    provider.embed(["a", "b"])
    assert len(provider.calls) == 2
    complete_call, embed_call = provider.calls
    assert complete_call.kind == "complete"
    assert complete_call.system == "the system prompt"
    assert complete_call.user == "the user prompt"
    assert complete_call.json_mode is True
    assert embed_call.kind == "embed"
    assert embed_call.texts == ["a", "b"]


def test_embeddings_are_deterministic_per_text() -> None:
    provider = FakeProvider()
    first = provider.embed(["same text"])[0]
    second = provider.embed(["same text"])[0]
    assert first == second
    different = provider.embed(["different text"])[0]
    assert different != first


def test_token_counts_are_marked_estimated() -> None:
    provider = FakeProvider()
    result = provider.complete("system", "user")
    assert result.tokens_estimated is True
