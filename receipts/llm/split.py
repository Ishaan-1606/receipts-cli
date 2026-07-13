"""Split provider — chat via one provider, embeddings via another.

Exists for one big reason: Anthropic has no embeddings API, so Claude
alone cannot run the verification pipeline (KB search embeds the query
at verify time). With a split, chat goes to the configured provider and
embeddings go to ``RECEIPTS_EMBED_PROVIDER``:

    RECEIPTS_PROVIDER=anthropic
    RECEIPTS_EMBED_PROVIDER=gemini

The embed provider MUST match whatever embedded the knowledge base —
vectors from different models are not comparable.
"""

from __future__ import annotations

from receipts.llm.provider import CompletionResult, LLMProvider

_OWN_ATTRS = {"_chat", "_embed"}


class SplitProvider(LLMProvider):
    """Composite provider: ``complete`` and ``embed`` go to different backends."""

    def __init__(self, chat: LLMProvider, embed: LLMProvider) -> None:
        object.__setattr__(self, "_chat", chat)
        object.__setattr__(self, "_embed", embed)

    @property
    def name(self) -> str:
        # The chat provider's name drives downstream behavior (e.g. the
        # batching heuristic cares about the model answering prompts).
        return self._chat.name

    @property
    def embed_provider_name(self) -> str:
        return self._embed.name

    @property
    def chat_model(self) -> str | None:
        return getattr(self._chat, "chat_model", None)

    @property
    def embed_model(self) -> str | None:
        return getattr(self._embed, "embed_model", None)

    def complete(
        self, system: str, user: str, *, json_mode: bool = False
    ) -> CompletionResult:
        return self._chat.complete(system, user, json_mode=json_mode)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._embed.embed(texts)

    def check_available(self) -> None:
        """Validate the chat backend up front when it supports probing."""
        check = getattr(self._chat, "check_available", None)
        if callable(check):
            check()

    def __getattr__(self, item):
        chat = object.__getattribute__(self, "_chat")
        try:
            return getattr(chat, item)
        except AttributeError:
            return getattr(object.__getattribute__(self, "_embed"), item)

    def __setattr__(self, key, value):
        # Forward attribute writes (e.g. wait_callback) to whichever inner
        # providers understand them, so retry-wait notifications still work.
        forwarded = False
        for inner_name in ("_chat", "_embed"):
            inner = object.__getattribute__(self, inner_name)
            if hasattr(inner, key):
                setattr(inner, key, value)
                forwarded = True
        if not forwarded:
            object.__setattr__(self, key, value)
