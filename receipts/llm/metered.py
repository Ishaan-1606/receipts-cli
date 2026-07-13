"""Transparent metering wrapper — logs every LLM call to the token ledger.

Ground rule: every LLM call is metered and logged, even when the provider is
free. The factory wraps real providers in this class so no pipeline code has
to remember to log anything. Attribute access (``name``, ``wait_callback``,
``embed_model``, ...) is forwarded to the wrapped provider, so callers can't
tell the difference — and ledger failures never break an actual LLM call.
"""

from __future__ import annotations

from receipts.ledger.token_ledger import TokenLedger
from receipts.llm.provider import CompletionResult, LLMProvider


class MeteredProvider(LLMProvider):
    """Wraps any provider and records its calls in the SQLite token ledger."""

    def __init__(self, inner: LLMProvider, ledger: TokenLedger | None = None):
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "_ledger", ledger or TokenLedger())

    @property
    def name(self) -> str:
        return self._inner.name

    def complete(
        self, system: str, user: str, *, json_mode: bool = False
    ) -> CompletionResult:
        result = self._inner.complete(system, user, json_mode=json_mode)
        try:
            self._ledger.log(result)
        except Exception:
            pass  # metering must never break the actual call
        return result

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = self._inner.embed(texts)
        try:
            # Embedding APIs rarely report usage; estimate with chars/4 and
            # label it estimated so the ledger stays honest.
            est_tokens = max(1, sum(len(t) for t in texts) // 4)
            self._ledger.log(
                CompletionResult(
                    text="",
                    input_tokens=est_tokens,
                    output_tokens=0,
                    provider=self._inner.name,
                    model=getattr(self._inner, "embed_model", "embedding"),
                    tokens_estimated=True,
                )
            )
        except Exception:
            pass
        return vectors

    def __getattr__(self, item):
        return getattr(object.__getattribute__(self, "_inner"), item)

    def __setattr__(self, key, value):
        # Forward attribute writes (e.g. wait_callback) to the real provider.
        setattr(object.__getattribute__(self, "_inner"), key, value)
