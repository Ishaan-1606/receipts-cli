"""In-memory fake provider for tests and offline demos.

No network, deterministic, and it records every call so tests can assert on
exactly what was sent. Token counts use a crude chars/4 heuristic on purpose:
real estimation (tiktoken) lives only in the Ollama provider, because tiktoken
downloads its encoding file on first use and the test suite must run with zero
network access.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from receipts.llm.provider import CompletionResult, LLMProvider


def _rough_token_count(text: str) -> int:
    return max(1, len(text) // 4)


@dataclass
class RecordedCall:
    kind: str  # "complete" | "embed"
    system: str | None = None
    user: str | None = None
    json_mode: bool = False
    texts: list[str] = field(default_factory=list)


class FakeProvider(LLMProvider):
    """Deterministic offline stand-in for a real LLM backend.

    ``responses`` are returned by ``complete`` in order; once exhausted (or if
    none were given) a fixed canned response is returned. Embeddings are
    derived from a hash of the input text, so the same text always maps to the
    same vector.
    """

    name = "fake"

    def __init__(
        self,
        responses: list[str] | None = None,
        *,
        model: str = "fake-model",
        embedding_dim: int = 8,
    ) -> None:
        self._responses = list(responses or [])
        self.model = model
        self.embedding_dim = embedding_dim
        self.calls: list[RecordedCall] = []

    def complete(
        self, system: str, user: str, *, json_mode: bool = False
    ) -> CompletionResult:
        self.calls.append(
            RecordedCall("complete", system=system, user=user, json_mode=json_mode)
        )
        if self._responses:
            text = self._responses.pop(0)
        else:
            text = '{"fake": true}' if json_mode else "fake response"
        return CompletionResult(
            text=text,
            input_tokens=_rough_token_count(system) + _rough_token_count(user),
            output_tokens=_rough_token_count(text),
            provider=self.name,
            model=self.model,
            tokens_estimated=True,
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(RecordedCall("embed", texts=list(texts)))
        return [self._vector_for(text) for text in texts]

    def _vector_for(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        return [digest[i % len(digest)] / 255.0 for i in range(self.embedding_dim)]
