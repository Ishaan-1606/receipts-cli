"""Per-provider, per-model pricing in dollars per 1K tokens.

Ollama is always $0 (local). For paid providers the prices here are
approximate list prices as of mid-2026 — the ledger uses them for cost
*estimates*, not billing. When a model isn't in the table the ledger
falls back to $0 and labels the cost as unknown.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelPricing:
    input_per_1k: float
    output_per_1k: float


_TABLE: dict[str, dict[str, ModelPricing]] = {
    "ollama": {},
    "gemini": {
        "gemini-3.5-flash": ModelPricing(0.0, 0.0),
        "gemini-3.1-flash-lite": ModelPricing(0.0, 0.0),
        "gemini-2.5-flash-lite": ModelPricing(0.0, 0.0),
        "gemini-2.0-flash": ModelPricing(0.0, 0.0),
        "gemini-embedding-2": ModelPricing(0.0, 0.0),
        "gemini-embedding-001": ModelPricing(0.0, 0.0),
    },
    "anthropic": {
        "claude-sonnet-4-20250514": ModelPricing(0.003, 0.015),
        "claude-haiku-3-5-20241022": ModelPricing(0.0008, 0.004),
    },
    "openai": {
        "gpt-4o-mini": ModelPricing(0.00015, 0.0006),
        "gpt-4o": ModelPricing(0.0025, 0.01),
        "text-embedding-3-small": ModelPricing(0.00002, 0.0),
    },
    "fake": {},
}


def cost_estimate(
    provider: str, model: str, input_tokens: int, output_tokens: int
) -> float:
    """Estimated cost in USD. Returns 0.0 for local/free providers."""
    provider_table = _TABLE.get(provider, {})
    pricing = provider_table.get(model)
    if pricing is None:
        return 0.0
    return (
        input_tokens / 1000 * pricing.input_per_1k
        + output_tokens / 1000 * pricing.output_per_1k
    )
