"""Settings loading — pure env-mapping in, Settings out, no filesystem."""

from __future__ import annotations

from receipts.config import (
    DEFAULT_GEMINI_CHAT_MODEL,
    DEFAULT_OLLAMA_CHAT_MODEL,
    DEFAULT_OLLAMA_HOST,
    load_settings,
)


def test_defaults_with_empty_env() -> None:
    settings = load_settings(env={})
    assert settings.provider == "ollama"
    assert settings.ollama_host == DEFAULT_OLLAMA_HOST
    assert settings.ollama_chat_model == DEFAULT_OLLAMA_CHAT_MODEL
    assert settings.gemini_api_key is None
    assert settings.gemini_chat_model == DEFAULT_GEMINI_CHAT_MODEL


def test_env_overrides_win() -> None:
    settings = load_settings(
        env={
            "RECEIPTS_PROVIDER": "Gemini",
            "OLLAMA_HOST": "http://somewhere:11434",
            "OLLAMA_CHAT_MODEL": "gemma3:4b",
            "GEMINI_API_KEY": "test-key",
            "GEMINI_CHAT_MODEL": "gemini-3.1-flash-lite",
        }
    )
    assert settings.provider == "gemini"  # normalized to lowercase
    assert settings.ollama_host == "http://somewhere:11434"
    assert settings.ollama_chat_model == "gemma3:4b"
    assert settings.gemini_api_key == "test-key"
    assert settings.gemini_chat_model == "gemini-3.1-flash-lite"


def test_empty_string_key_means_no_key() -> None:
    settings = load_settings(env={"GEMINI_API_KEY": ""})
    assert settings.gemini_api_key is None
