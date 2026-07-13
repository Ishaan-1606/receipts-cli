"""Abstract LLM provider interface.

Every concrete provider (Ollama, Gemini, Anthropic, OpenAI) implements this
interface. Tool code only ever talks to ``LLMProvider`` and gets instances
from :mod:`receipts.llm.factory` — never by importing a concrete provider
directly.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class CompletionResult:
    """A completed LLM call plus the usage numbers the ledger needs."""

    text: str
    input_tokens: int
    output_tokens: int
    provider: str
    model: str
    tokens_estimated: bool = False
    """True when token counts were estimated locally (e.g. via tiktoken for
    Ollama) rather than reported by the provider."""


class LLMProvider(ABC):
    """Interface every LLM backend implements."""

    name: str

    @abstractmethod
    def complete(
        self, system: str, user: str, *, json_mode: bool = False
    ) -> CompletionResult:
        """Return response text plus token usage (input/output) for the ledger."""

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding vector per input text, in order."""
