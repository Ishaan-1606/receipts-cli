"""OPENAI_BASE_URL tests — OpenAI-compatible endpoints stay pure BYOK."""

from __future__ import annotations

from unittest import mock

from receipts.config import load_settings
from receipts.llm.openai_provider import OpenAIProvider


def test_settings_reads_base_url():
    settings = load_settings(env={"OPENAI_BASE_URL": "https://api.groq.com/openai/v1"})
    assert settings.openai_base_url == "https://api.groq.com/openai/v1"


def test_settings_base_url_default_none():
    settings = load_settings(env={})
    assert settings.openai_base_url is None


def test_settings_blank_base_url_is_none():
    settings = load_settings(env={"OPENAI_BASE_URL": "   "})
    assert settings.openai_base_url is None


def test_provider_passes_base_url_to_client():
    with mock.patch("receipts.llm.openai_provider.openai.OpenAI") as client_cls:
        OpenAIProvider(
            api_key="test-key",
            base_url="https://openrouter.ai/api/v1",
        )
    client_cls.assert_called_once_with(
        api_key="test-key", base_url="https://openrouter.ai/api/v1"
    )


def test_provider_omits_base_url_when_unset():
    with mock.patch("receipts.llm.openai_provider.openai.OpenAI") as client_cls:
        OpenAIProvider(api_key="test-key")
    client_cls.assert_called_once_with(api_key="test-key")
