"""SECONDARY provider — Google Gemini via a free-tier Google AI Studio key.

API facts verified against the installed google-genai 2.10.0 package:
``client.models.generate_content`` takes keyword-only params with the system
prompt in ``config.system_instruction``; ``response.text`` is Optional (None
on safety blocks); real token usage lives in ``response.usage_metadata``
(``prompt_token_count`` / ``candidates_token_count`` / ``thoughts_token_count``,
all Optional). We read GEMINI_API_KEY from our own config and pass it
explicitly, because the SDK would otherwise let a stray GOOGLE_API_KEY env var
silently take precedence.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from typing import TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

from receipts.errors import ProviderConfigError, ProviderUnavailableError
from receipts.llm.provider import CompletionResult, LLMProvider

_T = TypeVar("_T")

# Free-tier quotas reset on a one-minute window, so waiting out the window
# and retrying almost always succeeds. Waits are cumulative per call.
_RATE_LIMIT_BACKOFF_S = (20, 30, 45, 60, 60)

# 429 = quota window exhausted; 503 = model temporarily overloaded
# ("high demand"). Both are transient and clear on their own.
_TRANSIENT_CODES = {429, 503}

_MISSING_KEY_HELP = """\
No Gemini API key configured.
  Get a free key at https://aistudio.google.com/apikey and set
  GEMINI_API_KEY=<your key> in your environment or local .env file."""

_BAD_KEY_HELP = """\
Gemini rejected your API key (HTTP {code}).
  Check that GEMINI_API_KEY is set to a valid key from
  https://aistudio.google.com/apikey (no quotes, no extra spaces)."""

_RATE_LIMIT_HELP = """\
Gemini free-tier rate limit hit (HTTP 429) and did not clear after several
retries. Wait a few minutes and re-run, or switch back to local Ollama:
  set RECEIPTS_PROVIDER=ollama (the default)."""

_DAILY_QUOTA_CHAT_OPTIONS = """\
  - switch to local Ollama for now: set RECEIPTS_PROVIDER=ollama
  - try a model with a separate quota: set GEMINI_CHAT_MODEL=gemini-flash-lite-latest"""

_DAILY_QUOTA_EMBED_OPTIONS = """\
  - route embeddings through local Ollama instead (no quota, faster):
    set RECEIPTS_EMBED_PROVIDER=ollama  (needs 'ollama pull nomic-embed-text';
    a knowledge base built on Gemini embeddings must be re-ingested after
    switching — embedding models can't be mixed within one knowledge base)"""


def _daily_quota_help(model: str, *, is_embed: bool) -> str:
    options = _DAILY_QUOTA_EMBED_OPTIONS if is_embed else _DAILY_QUOTA_CHAT_OPTIONS
    return (
        f"Gemini free-tier DAILY quota exhausted for '{model}' (HTTP 429,"
        " per-day\nlimit) — retrying won't help until the quota resets at"
        " midnight Pacific.\nOptions:\n"
        f"{options}\n"
        "  - wait for the daily reset."
    )


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(
        self, *, api_key: str | None, chat_model: str, embed_model: str
    ) -> None:
        if not api_key:
            raise ProviderConfigError(_MISSING_KEY_HELP)
        self.chat_model = chat_model
        self.embed_model = embed_model
        self._client = genai.Client(api_key=api_key)
        # Optional hook so TUIs can surface retry waits in their status bar;
        # when unset, waits are announced on stderr (fine for plain CLI runs).
        self.wait_callback: Callable[[str, int], None] | None = None

    def check_available(self) -> None:
        """Validate the API key and chat model id up front (no tokens).

        A wrong model id otherwise fails on every one of dozens of calls
        mid-run; ``models.get`` is a free metadata call that catches it
        before any real work starts.
        """
        try:
            self._client.models.get(model=self.chat_model)
        except genai_errors.APIError as exc:
            raise self._translate_api_error(exc, model=self.chat_model) from exc

    def _notify_wait(self, reason: str, wait: int) -> None:
        if self.wait_callback is not None:
            try:
                self.wait_callback(reason, wait)
                return
            except Exception:
                pass
        print(
            f"[gemini] {reason} — waiting {wait}s before retrying...",
            file=sys.stderr,
        )

    def _with_rate_limit_retry(
        self, fn: Callable[[], _T], *, model: str | None = None
    ) -> _T:
        """Run an API call, waiting out transient 429/503s before giving up.

        Free-tier quotas (requests + tokens) reset every minute and
        "high demand" 503s clear on their own, so a paced retry converts
        a hard failure into a slower-but-successful run.
        """
        for wait in _RATE_LIMIT_BACKOFF_S:
            try:
                return fn()
            except genai_errors.APIError as exc:
                code = exc.code or 0
                if code not in _TRANSIENT_CODES:
                    raise
                # A per-DAY quota 429 won't clear until midnight Pacific —
                # waiting is pointless, so fail fast with a clear message.
                # Chat and embeddings have separate daily quotas, so the
                # message must name the exhausted model: suggesting a chat
                # model swap when the EMBED quota died sends the user down
                # a dead end.
                if code == 429 and "perday" in str(exc).lower():
                    exhausted = model or self.chat_model
                    raise ProviderUnavailableError(
                        _daily_quota_help(
                            exhausted, is_embed=exhausted == self.embed_model
                        )
                    ) from exc
                reason = (
                    "free-tier rate limit hit"
                    if code == 429
                    else "model overloaded (503)"
                )
                self._notify_wait(reason, wait)
                time.sleep(wait)
        return fn()

    def complete(
        self, system: str, user: str, *, json_mode: bool = False
    ) -> CompletionResult:
        config: dict = {"system_instruction": system}
        if json_mode:
            config["response_mime_type"] = "application/json"
        try:
            response = self._with_rate_limit_retry(
                lambda: self._client.models.generate_content(
                    model=self.chat_model, contents=user, config=config
                ),
                model=self.chat_model,
            )
        except genai_errors.APIError as exc:
            raise self._translate_api_error(exc, model=self.chat_model) from exc

        # response.text is None when the prompt was blocked or no text part
        # came back — surface an empty string, never invent content.
        text = response.text or ""
        usage = response.usage_metadata
        input_tokens = (usage.prompt_token_count or 0) if usage else 0
        output_tokens = 0
        if usage:
            # Thinking tokens are billed as output, so the ledger counts them.
            output_tokens = (usage.candidates_token_count or 0) + (
                usage.thoughts_token_count or 0
            )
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
        # A plain list[str] gets merged into ONE Content (each string becomes
        # a part of a single input), so the API returns a single embedding for
        # the whole batch. Wrapping each text in its own Content makes it a
        # true batch — verified against google-genai 2.10.0 + gemini-embedding-2.
        contents = [
            genai_types.Content(parts=[genai_types.Part(text=t)]) for t in texts
        ]
        try:
            response = self._with_rate_limit_retry(
                lambda: self._client.models.embed_content(
                    model=self.embed_model, contents=contents
                ),
                model=self.embed_model,
            )
        except genai_errors.APIError as exc:
            raise self._translate_api_error(exc, model=self.embed_model) from exc
        embeddings = [
            list(embedding.values or []) for embedding in response.embeddings or []
        ]
        if len(embeddings) != len(texts):
            raise ProviderUnavailableError(
                f"Gemini returned {len(embeddings)} embedding(s) for"
                f" {len(texts)} input(s). The embedding model"
                f" '{self.embed_model}' may not support batching — try a"
                " different GEMINI_EMBED_MODEL."
            )
        return embeddings

    @staticmethod
    def _translate_api_error(exc: genai_errors.APIError, *, model: str) -> Exception:
        code = exc.code or 0
        if code in (401, 403):
            return ProviderConfigError(_BAD_KEY_HELP.format(code=code))
        if code == 404:
            return ProviderConfigError(
                f"Gemini model '{model}' was not found. Set GEMINI_CHAT_MODEL /"
                " GEMINI_EMBED_MODEL to a current model id"
                " (see https://ai.google.dev/gemini-api/docs/models)."
            )
        if code == 429:
            return ProviderUnavailableError(_RATE_LIMIT_HELP)
        return ProviderUnavailableError(f"Gemini API error {code}: {exc.message}")
