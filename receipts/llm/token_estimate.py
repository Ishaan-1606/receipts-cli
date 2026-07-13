"""Local token-count estimation for providers that don't report usage.

Uses tiktoken's ``cl100k_base`` as a reasonable cross-model approximation.
Counts produced here are ESTIMATES and must be labeled as such in the ledger
(``CompletionResult.tokens_estimated=True``).

tiktoken downloads its encoding file on first use, so this module is only
imported by providers that already require network/daemon access (Ollama) —
never by the fake provider or the test suite.
"""

from __future__ import annotations

import functools

_CHARS_PER_TOKEN_FALLBACK = 4


@functools.lru_cache(maxsize=1)
def _encoding():
    import tiktoken

    return tiktoken.get_encoding("cl100k_base")


def estimate_tokens(text: str) -> int:
    """Estimated token count for ``text`` — never a measured value."""
    if not text:
        return 0
    # tiktoken 0.13.x has a known Windows crash (access violation in the Rust
    # backend) on certain inputs when called from a large scan loop.  The
    # chars/4 heuristic is accurate enough for the token-budget gate in the
    # artifact extractor, and tiktoken is still used by Ollama for per-call
    # ledger estimates where individual calls are short and isolated.
    return max(1, len(text) // _CHARS_PER_TOKEN_FALLBACK)
