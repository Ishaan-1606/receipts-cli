"""BYOK configuration.

All configuration comes from environment variables, optionally loaded from
``.env`` files (never committed). Resolution order (first hit wins):

1. real environment variables
2. ``.env`` in the current working directory (per-project overrides)
3. ``~/.receipts/.env`` (user-level config, written by ``receipts setup``)

No key is ever hardcoded, and no default points at a paid API — the default
provider is local Ollama.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

GLOBAL_CONFIG_PATH = Path.home() / ".receipts" / ".env"

DEFAULT_PROVIDER = "ollama"
DEFAULT_OLLAMA_HOST = "http://localhost:11434"
# Defaults chosen from what is actually pulled on the dev machine (see
# SETUP.md for how to change them or pull alternatives).
DEFAULT_OLLAMA_CHAT_MODEL = "gpt-oss:20b"
DEFAULT_OLLAMA_EMBED_MODEL = "nomic-embed-text"
# Current free-tier Gemini models (verified against ai.google.dev, July 2026).
DEFAULT_GEMINI_CHAT_MODEL = "gemini-3.5-flash"
DEFAULT_GEMINI_EMBED_MODEL = "gemini-embedding-2"
DEFAULT_ANTHROPIC_CHAT_MODEL = "claude-sonnet-4-20250514"
DEFAULT_OPENAI_CHAT_MODEL = "gpt-4o-mini"
DEFAULT_OPENAI_EMBED_MODEL = "text-embedding-3-small"


@dataclass(frozen=True)
class Settings:
    provider: str = DEFAULT_PROVIDER
    # Optional separate provider for embeddings (RECEIPTS_EMBED_PROVIDER).
    # Needed for chat providers without an embeddings API (Anthropic).
    # None = embeddings use the same provider as chat.
    embed_provider: str | None = None
    ollama_host: str = DEFAULT_OLLAMA_HOST
    ollama_chat_model: str = DEFAULT_OLLAMA_CHAT_MODEL
    ollama_embed_model: str = DEFAULT_OLLAMA_EMBED_MODEL
    gemini_api_key: str | None = None
    gemini_chat_model: str = DEFAULT_GEMINI_CHAT_MODEL
    gemini_embed_model: str = DEFAULT_GEMINI_EMBED_MODEL
    anthropic_api_key: str | None = None
    anthropic_chat_model: str = DEFAULT_ANTHROPIC_CHAT_MODEL
    openai_api_key: str | None = None
    openai_chat_model: str = DEFAULT_OPENAI_CHAT_MODEL
    openai_embed_model: str = DEFAULT_OPENAI_EMBED_MODEL
    # Optional OpenAI-compatible endpoint (Groq, OpenRouter, local servers).
    # No default — leaving it unset means the official OpenAI API.
    openai_base_url: str | None = None


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Build Settings from environment variables.

    When ``env`` is not injected (normal runtime), a local ``.env`` file is
    loaded first; real environment variables always win over ``.env`` values.
    Tests pass an explicit ``env`` mapping and never touch the process
    environment or the filesystem.
    """
    if env is None:
        # dotenv never overrides variables that are already set, so loading
        # the project .env first makes it win over the user-level file.
        load_dotenv()
        if GLOBAL_CONFIG_PATH.is_file():
            load_dotenv(GLOBAL_CONFIG_PATH)
        env = os.environ
    return Settings(
        provider=env.get("RECEIPTS_PROVIDER", DEFAULT_PROVIDER).strip().lower(),
        embed_provider=(env.get("RECEIPTS_EMBED_PROVIDER", "").strip().lower() or None),
        ollama_host=env.get("OLLAMA_HOST", DEFAULT_OLLAMA_HOST).strip(),
        ollama_chat_model=env.get(
            "OLLAMA_CHAT_MODEL", DEFAULT_OLLAMA_CHAT_MODEL
        ).strip(),
        ollama_embed_model=env.get(
            "OLLAMA_EMBED_MODEL", DEFAULT_OLLAMA_EMBED_MODEL
        ).strip(),
        gemini_api_key=env.get("GEMINI_API_KEY") or None,
        gemini_chat_model=env.get(
            "GEMINI_CHAT_MODEL", DEFAULT_GEMINI_CHAT_MODEL
        ).strip(),
        gemini_embed_model=env.get(
            "GEMINI_EMBED_MODEL", DEFAULT_GEMINI_EMBED_MODEL
        ).strip(),
        anthropic_api_key=env.get("ANTHROPIC_API_KEY") or None,
        anthropic_chat_model=env.get(
            "ANTHROPIC_CHAT_MODEL", DEFAULT_ANTHROPIC_CHAT_MODEL
        ).strip(),
        openai_api_key=env.get("OPENAI_API_KEY") or None,
        openai_chat_model=env.get(
            "OPENAI_CHAT_MODEL", DEFAULT_OPENAI_CHAT_MODEL
        ).strip(),
        openai_embed_model=env.get(
            "OPENAI_EMBED_MODEL", DEFAULT_OPENAI_EMBED_MODEL
        ).strip(),
        openai_base_url=(env.get("OPENAI_BASE_URL") or "").strip() or None,
    )
