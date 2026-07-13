"""Provider contract tests.

Every provider must satisfy this contract. The suite runs only against the
in-memory FakeProvider so it needs zero network access and no running Ollama;
live providers can be added to the fixture params later behind an opt-in
marker.
"""

from __future__ import annotations

import pytest

from receipts.llm.fake_provider import FakeProvider
from receipts.llm.provider import CompletionResult, LLMProvider


@pytest.fixture(params=["fake"])
def provider(request: pytest.FixtureRequest) -> LLMProvider:
    if request.param == "fake":
        return FakeProvider()
    raise ValueError(f"unknown provider fixture: {request.param}")


class TestCompleteContract:
    def test_returns_completion_result_with_text(self, provider: LLMProvider) -> None:
        result = provider.complete("You are a test assistant.", "Say something.")
        assert isinstance(result, CompletionResult)
        assert isinstance(result.text, str)
        assert result.text

    def test_reports_token_usage_for_the_ledger(self, provider: LLMProvider) -> None:
        result = provider.complete("You are a test assistant.", "Say something.")
        assert result.input_tokens > 0
        assert result.output_tokens > 0
        assert result.provider
        assert result.model
        assert isinstance(result.tokens_estimated, bool)

    def test_json_mode_is_accepted(self, provider: LLMProvider) -> None:
        result = provider.complete("Return JSON.", "Give me JSON.", json_mode=True)
        assert isinstance(result, CompletionResult)
        assert result.text


class TestEmbedContract:
    def test_one_vector_per_text_in_order(self, provider: LLMProvider) -> None:
        texts = ["first text", "second text", "third text"]
        vectors = provider.embed(texts)
        assert len(vectors) == len(texts)
        for vector in vectors:
            assert len(vector) > 0
            assert all(isinstance(value, float) for value in vector)

    def test_all_vectors_have_the_same_dimension(self, provider: LLMProvider) -> None:
        vectors = provider.embed(["alpha", "a much longer text about something else"])
        assert len({len(vector) for vector in vectors}) == 1

    def test_empty_input_gives_empty_output(self, provider: LLMProvider) -> None:
        assert provider.embed([]) == []
