"""Provider factory — the only place tool code gets a provider from.

Reads ``RECEIPTS_PROVIDER`` (via Settings), defaulting to ``ollama``. Never
silently falls back to a different provider than the one configured; when the
configured provider can't work, it fails with a message that says exactly
what to do next.

Concrete providers are imported lazily so that, e.g., an Ollama-only user
never imports the Gemini SDK, and the test suite can exercise factory logic
without any provider SDK side effects.
"""

from __future__ import annotations

from receipts.config import Settings, load_settings
from receipts.errors import ProviderConfigError
from receipts.llm.provider import LLMProvider

_VALID_HINT = (
    "Valid values: ollama (default), gemini, anthropic, openai,"
    " fake (offline testing)."
)


def get_provider(
    settings: Settings | None = None, *, verify: bool = True
) -> LLMProvider:
    """Return the configured provider, ready to use.

    With ``verify=True`` (the default), provider reachability / model ids
    are probed up front so the user gets a friendly actionable error
    immediately instead of a failure on the first real call.

    When ``RECEIPTS_EMBED_PROVIDER`` names a different provider, chat and
    embeddings are split — this is how Claude (no embeddings API) works:
    RECEIPTS_PROVIDER=anthropic + RECEIPTS_EMBED_PROVIDER=gemini.
    """
    if settings is None:
        settings = load_settings()
    name = settings.provider

    if name == "fake":
        from receipts.llm.fake_provider import FakeProvider

        # Deliberately unmetered: the fake provider exists for offline tests,
        # which must not write to the user's real ledger database.
        return FakeProvider()

    provider = _build_provider(name, settings, verify=verify)

    embed_name = settings.embed_provider
    if embed_name and embed_name != name:
        if embed_name == "anthropic":
            raise ProviderConfigError(
                "Anthropic has no embeddings API and can't be the embed"
                " provider. Set RECEIPTS_EMBED_PROVIDER to ollama, gemini,"
                " or openai."
            )
        from receipts.llm.split import SplitProvider

        # The embed backend's chat model is never used — skip its probe.
        embed = _build_provider(embed_name, settings, verify=False)
        provider = SplitProvider(provider, embed)

    return _metered(provider)


def _build_provider(name: str, settings: Settings, *, verify: bool) -> LLMProvider:
    """Construct one concrete provider (unmetered, unsplit)."""
    if name == "ollama":
        from receipts.llm.ollama_provider import OllamaProvider

        provider = OllamaProvider(
            host=settings.ollama_host,
            chat_model=settings.ollama_chat_model,
            embed_model=settings.ollama_embed_model,
        )
        if verify:
            provider.check_available()
        return provider

    if name == "gemini":
        from receipts.llm.gemini_provider import GeminiProvider

        provider = GeminiProvider(
            api_key=settings.gemini_api_key,
            chat_model=settings.gemini_chat_model,
            embed_model=settings.gemini_embed_model,
        )
        if verify:
            provider.check_available()
        return provider

    if name == "anthropic":
        from receipts.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider(
            api_key=settings.anthropic_api_key,
            chat_model=settings.anthropic_chat_model,
        )

    if name == "openai":
        from receipts.llm.openai_provider import OpenAIProvider

        return OpenAIProvider(
            api_key=settings.openai_api_key,
            chat_model=settings.openai_chat_model,
            embed_model=settings.openai_embed_model,
            base_url=settings.openai_base_url,
        )

    if name == "fake":
        from receipts.llm.fake_provider import FakeProvider

        return FakeProvider()

    raise ProviderConfigError(f"Unknown provider '{name}'. {_VALID_HINT}")


def _metered(provider: LLMProvider) -> LLMProvider:
    """Wrap a real provider so every call lands in the token ledger."""
    from receipts.llm.metered import MeteredProvider

    return MeteredProvider(provider)
