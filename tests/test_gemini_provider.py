"""Offline tests for GeminiProvider — batching and 429 retry behavior.

The genai client is fully mocked; no network access, no real key.
"""

from __future__ import annotations

from unittest import mock

import pytest
from google.genai import errors as genai_errors

from receipts.errors import ProviderUnavailableError
from receipts.llm.gemini_provider import GeminiProvider


def _make_provider() -> GeminiProvider:
    with mock.patch("receipts.llm.gemini_provider.genai.Client"):
        return GeminiProvider(
            api_key="test-key-not-real",
            chat_model="test-chat",
            embed_model="test-embed",
        )


def _api_error(code: int) -> genai_errors.APIError:
    return genai_errors.APIError(code, {"error": {"message": "boom"}})


def _embed_response(n: int, dim: int = 4):
    resp = mock.Mock()
    resp.embeddings = []
    for i in range(n):
        emb = mock.Mock()
        emb.values = [float(i)] * dim
        resp.embeddings.append(emb)
    return resp


def test_embed_wraps_each_text_in_own_content():
    provider = _make_provider()
    provider._client.models.embed_content.return_value = _embed_response(3)

    vecs = provider.embed(["a", "b", "c"])

    assert len(vecs) == 3
    contents = provider._client.models.embed_content.call_args.kwargs["contents"]
    assert len(contents) == 3
    # Each content is a separate Content object, not a bare string
    assert contents[0].parts[0].text == "a"
    assert contents[2].parts[0].text == "c"


def test_embed_raises_on_count_mismatch():
    provider = _make_provider()
    # Model ignores batching and returns 1 embedding for 3 texts
    provider._client.models.embed_content.return_value = _embed_response(1)

    with pytest.raises(ProviderUnavailableError, match="1 embedding"):
        provider.embed(["a", "b", "c"])


def test_embed_empty_list_no_api_call():
    provider = _make_provider()
    assert provider.embed([]) == []
    provider._client.models.embed_content.assert_not_called()


def test_embed_retries_on_429_then_succeeds():
    provider = _make_provider()
    provider._client.models.embed_content.side_effect = [
        _api_error(429),
        _api_error(429),
        _embed_response(2),
    ]

    with mock.patch("receipts.llm.gemini_provider.time.sleep") as sleep:
        vecs = provider.embed(["a", "b"])

    assert len(vecs) == 2
    assert sleep.call_count == 2


def test_embed_gives_up_after_max_429_retries():
    provider = _make_provider()
    provider._client.models.embed_content.side_effect = _api_error(429)

    with (
        mock.patch("receipts.llm.gemini_provider.time.sleep"),
        pytest.raises(ProviderUnavailableError, match="rate limit"),
    ):
        provider.embed(["a"])


def test_embed_non_429_error_not_retried():
    from receipts.errors import ProviderConfigError

    provider = _make_provider()
    provider._client.models.embed_content.side_effect = _api_error(404)

    with mock.patch("receipts.llm.gemini_provider.time.sleep") as sleep:
        with pytest.raises(ProviderConfigError):
            provider.embed(["a"])

    sleep.assert_not_called()
    assert provider._client.models.embed_content.call_count == 1


def test_complete_retries_on_429_then_succeeds():
    provider = _make_provider()
    ok = mock.Mock()
    ok.text = "hello"
    ok.usage_metadata = None
    provider._client.models.generate_content.side_effect = [
        _api_error(429),
        ok,
    ]

    with mock.patch("receipts.llm.gemini_provider.time.sleep") as sleep:
        result = provider.complete("sys", "user")

    assert result.text == "hello"
    assert sleep.call_count == 1


def test_complete_retries_on_503_high_demand():
    provider = _make_provider()
    ok = mock.Mock()
    ok.text = "recovered"
    ok.usage_metadata = None
    provider._client.models.generate_content.side_effect = [
        _api_error(503),
        _api_error(503),
        ok,
    ]

    with mock.patch("receipts.llm.gemini_provider.time.sleep") as sleep:
        result = provider.complete("sys", "user")

    assert result.text == "recovered"
    assert sleep.call_count == 2


def test_embed_retries_on_503():
    provider = _make_provider()
    provider._client.models.embed_content.side_effect = [
        _api_error(503),
        _embed_response(1),
    ]

    with mock.patch("receipts.llm.gemini_provider.time.sleep"):
        vecs = provider.embed(["a"])

    assert len(vecs) == 1


def test_complete_400_not_retried():
    provider = _make_provider()
    provider._client.models.generate_content.side_effect = _api_error(400)

    with mock.patch("receipts.llm.gemini_provider.time.sleep") as sleep:
        with pytest.raises(ProviderUnavailableError):
            provider.complete("sys", "user")

    sleep.assert_not_called()
    assert provider._client.models.generate_content.call_count == 1


def test_daily_quota_429_fails_fast_without_retry():
    provider = _make_provider()
    provider._client.models.generate_content.side_effect = genai_errors.APIError(
        429,
        {
            "error": {
                "message": "You exceeded your quota. quota_id: "
                "GenerateRequestsPerDayPerProjectPerModel-FreeTier"
            }
        },
    )

    with mock.patch("receipts.llm.gemini_provider.time.sleep") as sleep:
        with pytest.raises(ProviderUnavailableError, match="DAILY quota"):
            provider.complete("sys", "user")

    sleep.assert_not_called()
    assert provider._client.models.generate_content.call_count == 1


def test_daily_quota_message_names_the_chat_model():
    """The chat-quota message must name the model and suggest a REAL model id.

    It used to suggest 'gemini-3.5-flash-lite', which does not exist — the
    evergreen '-latest' alias can't go stale the same way.
    """
    provider = _make_provider()
    provider._client.models.generate_content.side_effect = genai_errors.APIError(
        429,
        {"error": {"message": "quota_id: GenerateRequestsPerDayPerProjectPerModel"}},
    )

    with mock.patch("receipts.llm.gemini_provider.time.sleep"):
        with pytest.raises(ProviderUnavailableError) as excinfo:
            provider.complete("sys", "user")

    message = str(excinfo.value)
    assert "'test-chat'" in message
    assert "gemini-flash-lite-latest" in message
    assert "gemini-3.5-flash-lite" not in message


def test_daily_quota_on_embed_recommends_ollama_embeddings():
    """Embed quota exhaustion must NOT suggest swapping the chat model.

    Chat and embeddings have separate daily quotas; when the embed quota
    dies (free tier: 1,000 requests/day), a chat-model swap fixes nothing.
    The right advice is RECEIPTS_EMBED_PROVIDER=ollama.
    """
    provider = _make_provider()
    provider._client.models.embed_content.side_effect = genai_errors.APIError(
        429,
        {"error": {"message": "Quota exceeded: EmbedContentRequestsPerDayPerProject"}},
    )

    with mock.patch("receipts.llm.gemini_provider.time.sleep"):
        with pytest.raises(ProviderUnavailableError) as excinfo:
            provider.embed(["some text"])

    message = str(excinfo.value)
    assert "'test-embed'" in message
    assert "RECEIPTS_EMBED_PROVIDER=ollama" in message
    assert "GEMINI_CHAT_MODEL" not in message


def test_check_available_validates_model():
    provider = _make_provider()
    provider._client.models.get.return_value = mock.Mock()

    provider.check_available()  # no raise

    provider._client.models.get.assert_called_once_with(model="test-chat")


def test_check_available_bad_model_fails_fast():
    from receipts.errors import ProviderConfigError

    provider = _make_provider()
    provider._client.models.get.side_effect = _api_error(404)

    with pytest.raises(ProviderConfigError, match="was not found"):
        provider.check_available()


def test_check_available_bad_key_fails_fast():
    from receipts.errors import ProviderConfigError

    provider = _make_provider()
    provider._client.models.get.side_effect = _api_error(403)

    with pytest.raises(ProviderConfigError, match="rejected"):
        provider.check_available()


def test_wait_callback_invoked_instead_of_stderr():
    provider = _make_provider()
    ok = mock.Mock()
    ok.text = "done"
    ok.usage_metadata = None
    provider._client.models.generate_content.side_effect = [_api_error(429), ok]

    waits: list[tuple[str, int]] = []
    provider.wait_callback = lambda reason, wait: waits.append((reason, wait))

    with mock.patch("receipts.llm.gemini_provider.time.sleep"):
        result = provider.complete("sys", "user")

    assert result.text == "done"
    assert len(waits) == 1
    assert "rate limit" in waits[0][0]
    assert waits[0][1] > 0
