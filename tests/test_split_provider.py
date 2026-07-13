"""Split provider tests — chat and embeddings on different backends."""

from __future__ import annotations

import pytest

from receipts.config import load_settings
from receipts.errors import ProviderConfigError
from receipts.llm.factory import get_provider
from receipts.llm.fake_provider import FakeProvider
from receipts.llm.metered import MeteredProvider
from receipts.llm.split import SplitProvider


def _split() -> tuple[FakeProvider, FakeProvider, SplitProvider]:
    chat = FakeProvider(model="chat-model")
    embed = FakeProvider(model="embed-side")
    return chat, embed, SplitProvider(chat, embed)


def test_complete_routes_to_chat():
    chat, embed, split = _split()

    split.complete("sys", "user")

    assert len(chat.calls) == 1
    assert not embed.calls


def test_embed_routes_to_embed_backend():
    chat, embed, split = _split()

    split.embed(["a", "b"])

    assert len(embed.calls) == 1
    assert not chat.calls


def test_name_is_chat_providers():
    _, _, split = _split()
    assert split.name == "fake"  # chat provider's name drives batching etc.


def test_wait_callback_forwarded_to_inners():
    chat, embed, split = _split()
    chat.wait_callback = None  # give the inner the attribute
    cb = lambda reason, wait: None  # noqa: E731

    split.wait_callback = cb

    assert chat.wait_callback is cb


def test_settings_reads_embed_provider():
    s = load_settings(env={"RECEIPTS_EMBED_PROVIDER": "gemini"})
    assert s.embed_provider == "gemini"
    assert load_settings(env={}).embed_provider is None


def test_factory_builds_split(monkeypatch):
    monkeypatch.setenv("RECEIPTS_PROVIDER", "ollama")
    monkeypatch.setenv("RECEIPTS_EMBED_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key-no-calls-made")

    provider = get_provider(verify=False)

    assert isinstance(provider, MeteredProvider)
    inner = provider._inner
    assert isinstance(inner, SplitProvider)
    assert inner.name == "ollama"
    assert inner.embed_provider_name == "gemini"
    assert inner.embed_model  # exposed from the embed backend


def test_factory_same_provider_no_split(monkeypatch):
    monkeypatch.setenv("RECEIPTS_PROVIDER", "ollama")
    monkeypatch.setenv("RECEIPTS_EMBED_PROVIDER", "ollama")

    provider = get_provider(verify=False)

    assert not isinstance(provider._inner, SplitProvider)


def test_factory_rejects_anthropic_as_embed(monkeypatch):
    monkeypatch.setenv("RECEIPTS_PROVIDER", "ollama")
    monkeypatch.setenv("RECEIPTS_EMBED_PROVIDER", "anthropic")

    with pytest.raises(ProviderConfigError, match="no embeddings API"):
        get_provider(verify=False)


def test_factory_rejects_unknown_embed_provider(monkeypatch):
    monkeypatch.setenv("RECEIPTS_PROVIDER", "ollama")
    monkeypatch.setenv("RECEIPTS_EMBED_PROVIDER", "banana")

    with pytest.raises(ProviderConfigError, match="Unknown provider"):
        get_provider(verify=False)


def test_anthropic_chat_with_gemini_embed(monkeypatch):
    """The Claude configuration this feature exists for."""
    monkeypatch.setenv("RECEIPTS_PROVIDER", "anthropic")
    monkeypatch.setenv("RECEIPTS_EMBED_PROVIDER", "gemini")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")

    provider = get_provider(verify=False)

    inner = provider._inner
    assert isinstance(inner, SplitProvider)
    assert inner.name == "anthropic"
    assert inner.embed_provider_name == "gemini"
