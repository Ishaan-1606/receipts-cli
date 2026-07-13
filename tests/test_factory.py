"""Factory behavior — always offline: reachability probes are monkeypatched."""

from __future__ import annotations

import pytest

from receipts.config import Settings
from receipts.errors import ProviderConfigError, ProviderUnavailableError
from receipts.llm.factory import get_provider
from receipts.llm.fake_provider import FakeProvider


def test_default_settings_select_ollama_without_network() -> None:
    provider = get_provider(Settings(), verify=False)
    assert provider.name == "ollama"


def test_ollama_unreachable_gives_actionable_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from receipts.llm.ollama_provider import OllamaProvider

    def refuse(self: OllamaProvider) -> None:
        raise ProviderUnavailableError(
            "Could not reach Ollama at http://localhost:11434.\n"
            "  - If Ollama isn't running, start it (open the Ollama app or run"
            " `ollama serve`).\n"
            "  - Or switch provider: set RECEIPTS_PROVIDER=gemini and"
            " GEMINI_API_KEY=<your free key>."
        )

    monkeypatch.setattr(OllamaProvider, "check_available", refuse)
    with pytest.raises(ProviderUnavailableError) as excinfo:
        get_provider(Settings())
    message = str(excinfo.value)
    assert "start it" in message
    assert "RECEIPTS_PROVIDER=gemini" in message


def test_gemini_without_key_fails_with_instructions() -> None:
    with pytest.raises(ProviderConfigError) as excinfo:
        get_provider(Settings(provider="gemini", gemini_api_key=None))
    message = str(excinfo.value)
    assert "GEMINI_API_KEY" in message
    assert "aistudio.google.com" in message


def test_fake_provider_is_available_for_offline_use() -> None:
    provider = get_provider(Settings(provider="fake"))
    assert isinstance(provider, FakeProvider)


def test_anthropic_without_key_fails_with_instructions() -> None:
    with pytest.raises(ProviderConfigError) as excinfo:
        get_provider(Settings(provider="anthropic", anthropic_api_key=None))
    assert "ANTHROPIC_API_KEY" in str(excinfo.value)


def test_openai_without_key_fails_with_instructions() -> None:
    with pytest.raises(ProviderConfigError) as excinfo:
        get_provider(Settings(provider="openai", openai_api_key=None))
    assert "OPENAI_API_KEY" in str(excinfo.value)


def test_unknown_provider_lists_valid_values() -> None:
    with pytest.raises(ProviderConfigError) as excinfo:
        get_provider(Settings(provider="chatgpt"))
    assert "ollama" in str(excinfo.value)
    assert "gemini" in str(excinfo.value)
