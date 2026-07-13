"""PRIMARY provider — local Ollama. Free, private, no API key needed.

API facts verified against the installed ollama 0.6.2 package:
``chat()`` returns a ``ChatResponse`` whose ``prompt_eval_count`` /
``eval_count`` are Optional and can be omitted (e.g. fully cached prompts),
an unreachable daemon raises the built-in ``ConnectionError`` on non-streaming
calls, and a missing model raises ``ollama.ResponseError`` with
``status_code == 404``.
"""

from __future__ import annotations

import httpx
import ollama

from receipts.errors import ProviderConfigError, ProviderUnavailableError
from receipts.llm.provider import CompletionResult, LLMProvider
from receipts.llm.token_estimate import estimate_tokens

_UNREACHABLE_HELP = """\
Could not reach Ollama at {host}.
  - If Ollama isn't running, start it (open the Ollama app or run `ollama serve`).
  - If it runs on a different address, set OLLAMA_HOST to the right URL.
  - Or switch provider: set RECEIPTS_PROVIDER=gemini and
    GEMINI_API_KEY=<your free key>."""

_MISSING_MODEL_HELP = """\
Ollama model '{model}' is not available locally.
  Pull it first:  ollama pull {model}
  Or point {env_var} at a model you already have (see `ollama list`)."""


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, *, host: str, chat_model: str, embed_model: str) -> None:
        self.host = host
        self.chat_model = chat_model
        self.embed_model = embed_model
        self._client = ollama.Client(host=host)

    def check_available(self) -> None:
        """Cheap reachability probe; raises a friendly error if the daemon is down."""
        try:
            self._client.list()
        except (ConnectionError, httpx.ConnectError) as exc:
            raise ProviderUnavailableError(
                _UNREACHABLE_HELP.format(host=self.host)
            ) from exc

    def complete(
        self, system: str, user: str, *, json_mode: bool = False
    ) -> CompletionResult:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        try:
            response = self._client.chat(
                model=self.chat_model,
                messages=messages,
                format="json" if json_mode else None,
            )
        except (ConnectionError, httpx.ConnectError) as exc:
            raise ProviderUnavailableError(
                _UNREACHABLE_HELP.format(host=self.host)
            ) from exc
        except ollama.ResponseError as exc:
            raise self._translate_response_error(
                exc, model=self.chat_model, env_var="OLLAMA_CHAT_MODEL"
            ) from exc

        text = response.message.content or ""
        input_tokens = response.prompt_eval_count
        output_tokens = response.eval_count
        # Ollama doesn't reliably report token counts; when either side is
        # missing we estimate locally and label the result as an estimate.
        estimated = input_tokens is None or output_tokens is None
        if input_tokens is None:
            input_tokens = estimate_tokens(system) + estimate_tokens(user)
        if output_tokens is None:
            output_tokens = estimate_tokens(text)
        return CompletionResult(
            text=text,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            provider=self.name,
            model=self.chat_model,
            tokens_estimated=estimated,
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            response = self._client.embed(model=self.embed_model, input=list(texts))
        except (ConnectionError, httpx.ConnectError) as exc:
            raise ProviderUnavailableError(
                _UNREACHABLE_HELP.format(host=self.host)
            ) from exc
        except ollama.ResponseError as exc:
            raise self._translate_response_error(
                exc, model=self.embed_model, env_var="OLLAMA_EMBED_MODEL"
            ) from exc
        return [list(vector) for vector in response.embeddings]

    @staticmethod
    def _translate_response_error(
        exc: ollama.ResponseError, *, model: str, env_var: str
    ) -> Exception:
        if exc.status_code == 404:
            return ProviderConfigError(
                _MISSING_MODEL_HELP.format(model=model, env_var=env_var)
            )
        return ProviderUnavailableError(
            f"Ollama returned an error (status {exc.status_code}): {exc.error}"
        )
