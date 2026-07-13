"""OpenAI provider — BYOK adapter for end users with their own API key.

Not used in the maintainer's own testing (no paid key). Exists so end users
who prefer GPT can ``pip install codebase-receipts-cli[openai]`` and set
``RECEIPTS_PROVIDER=openai`` with their own key.

API facts verified against the installed openai 2.44.0 package:
``client.chat.completions.create`` takes ``model``, ``messages`` (list of
dicts with role/content), ``response_format``. Response has ``.choices[0]
.message.content``, ``.usage`` with ``prompt_tokens`` / ``completion_tokens``.
``client.embeddings.create`` takes ``model``, ``input`` (list of strings).
Response has ``.data[i].embedding``.
Errors: ``AuthenticationError``, ``RateLimitError``, ``NotFoundError``.
"""

from __future__ import annotations

import openai

from receipts.errors import ProviderConfigError, ProviderUnavailableError
from receipts.llm.provider import CompletionResult, LLMProvider

_MISSING_KEY_HELP = """\
No OpenAI API key configured.
  Set OPENAI_API_KEY=<your key> in your environment or local .env file.
  This is a paid API — see https://platform.openai.com/ for pricing."""

_BAD_KEY_HELP = """\
OpenAI rejected your API key.
  Check that OPENAI_API_KEY is set to a valid key from
  https://platform.openai.com/ (no quotes, no extra spaces)."""

_DEFAULT_CHAT_MODEL = "gpt-4o-mini"
_DEFAULT_EMBED_MODEL = "text-embedding-3-small"


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(
        self,
        *,
        api_key: str | None,
        chat_model: str = _DEFAULT_CHAT_MODEL,
        embed_model: str = _DEFAULT_EMBED_MODEL,
        base_url: str | None = None,
    ) -> None:
        if not api_key:
            raise ProviderConfigError(_MISSING_KEY_HELP)
        self.chat_model = chat_model
        self.embed_model = embed_model
        self.base_url = base_url
        # base_url points at any OpenAI-compatible endpoint (Groq,
        # OpenRouter, a local server). None = the official OpenAI API.
        if base_url:
            self._client = openai.OpenAI(api_key=api_key, base_url=base_url)
        else:
            self._client = openai.OpenAI(api_key=api_key)

    def complete(
        self, system: str, user: str, *, json_mode: bool = False
    ) -> CompletionResult:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        kwargs: dict = {"model": self.chat_model, "messages": messages}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            response = self._client.chat.completions.create(**kwargs)
        except openai.AuthenticationError as exc:
            raise ProviderConfigError(_BAD_KEY_HELP) from exc
        except openai.RateLimitError as exc:
            raise ProviderUnavailableError(
                "OpenAI rate limit hit. Wait and retry, or switch to a"
                " local provider: set RECEIPTS_PROVIDER=ollama."
            ) from exc
        except openai.NotFoundError as exc:
            raise ProviderConfigError(
                f"OpenAI model '{self.chat_model}' was not found."
                " Set OPENAI_CHAT_MODEL to a valid model id"
                " (see https://platform.openai.com/docs/models)."
            ) from exc
        except openai.APIError as exc:
            raise ProviderUnavailableError(f"OpenAI API error: {exc.message}") from exc

        choice = response.choices[0] if response.choices else None
        text = (choice.message.content or "") if choice else ""

        usage = response.usage
        input_tokens = usage.prompt_tokens if usage else 0
        output_tokens = usage.completion_tokens if usage else 0

        return CompletionResult(
            text=text,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            provider=self.name,
            model=self.chat_model,
            tokens_estimated=usage is None,
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            response = self._client.embeddings.create(
                model=self.embed_model, input=list(texts)
            )
        except openai.AuthenticationError as exc:
            raise ProviderConfigError(_BAD_KEY_HELP) from exc
        except openai.APIError as exc:
            raise ProviderUnavailableError(f"OpenAI API error: {exc.message}") from exc

        sorted_data = sorted(response.data, key=lambda e: e.index)
        return [list(e.embedding) for e in sorted_data]
