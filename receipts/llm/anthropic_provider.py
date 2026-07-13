"""Anthropic provider — BYOK adapter for end users with their own API key.

Not used in the maintainer's own testing (no paid key). Exists so end users
who prefer Claude can ``pip install codebase-receipts-cli[anthropic]`` and
set ``RECEIPTS_PROVIDER=anthropic`` with their own key.

API facts verified against the installed anthropic 0.116.0 package:
``client.messages.create`` takes ``model``, ``max_tokens``, ``system``
(string), ``messages`` (list of dicts). Response has ``.content`` (list of
ContentBlock), ``.usage`` with ``input_tokens`` and ``output_tokens``.
Errors: ``AuthenticationError``, ``RateLimitError``, ``NotFoundError``.
Anthropic does not offer an embeddings API, so ``embed`` raises.
"""

from __future__ import annotations

import anthropic

from receipts.errors import ProviderConfigError, ProviderUnavailableError
from receipts.llm.provider import CompletionResult, LLMProvider

_MISSING_KEY_HELP = """\
No Anthropic API key configured.
  Set ANTHROPIC_API_KEY=<your key> in your environment or local .env file.
  This is a paid API — see https://console.anthropic.com/ for pricing."""

_BAD_KEY_HELP = """\
Anthropic rejected your API key.
  Check that ANTHROPIC_API_KEY is set to a valid key from
  https://console.anthropic.com/ (no quotes, no extra spaces)."""

_NO_EMBED_HELP = """\
Anthropic does not offer an embeddings API.
  Use a different provider for ingestion (e.g. RECEIPTS_PROVIDER=ollama),
  then switch to anthropic for verification/rewriting only."""


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(
        self, *, api_key: str | None, chat_model: str, max_tokens: int = 4096
    ) -> None:
        if not api_key:
            raise ProviderConfigError(_MISSING_KEY_HELP)
        self.chat_model = chat_model
        self.max_tokens = max_tokens
        self._client = anthropic.Anthropic(api_key=api_key)

    def complete(
        self, system: str, user: str, *, json_mode: bool = False
    ) -> CompletionResult:
        messages = [{"role": "user", "content": user}]
        try:
            response = self._client.messages.create(
                model=self.chat_model,
                max_tokens=self.max_tokens,
                system=system,
                messages=messages,
            )
        except anthropic.AuthenticationError as exc:
            raise ProviderConfigError(_BAD_KEY_HELP) from exc
        except anthropic.RateLimitError as exc:
            raise ProviderUnavailableError(
                "Anthropic rate limit hit. Wait and retry, or switch to a"
                " local provider: set RECEIPTS_PROVIDER=ollama."
            ) from exc
        except anthropic.NotFoundError as exc:
            raise ProviderConfigError(
                f"Anthropic model '{self.chat_model}' was not found."
                " Set ANTHROPIC_CHAT_MODEL to a valid model id"
                " (see https://docs.anthropic.com/en/docs/about-claude/models)."
            ) from exc
        except anthropic.APIError as exc:
            raise ProviderUnavailableError(
                f"Anthropic API error: {exc.message}"
            ) from exc

        text = ""
        for block in response.content:
            if block.type == "text":
                text += block.text

        usage = response.usage
        return CompletionResult(
            text=text,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            provider=self.name,
            model=self.chat_model,
            tokens_estimated=False,
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise ProviderConfigError(_NO_EMBED_HELP)
