"""Persistent status bar showing live token count and session cost."""

from __future__ import annotations

from textual.reactive import reactive
from textual.widgets import Static


class StatusBar(Static):
    """Footer-style bar displaying token usage, cost, and provider."""

    input_tokens = reactive(0)
    output_tokens = reactive(0)
    provider_name = reactive("—")
    status_text = reactive("Ready")

    DEFAULT_CSS = """
    StatusBar {
        dock: bottom;
        height: 1;
        background: $primary-background;
        color: $text;
        padding: 0 1;
    }
    """

    def render(self) -> str:
        total = self.input_tokens + self.output_tokens
        return (
            f" {self.status_text}"
            f"  |  tokens: {total:,}"
            f" (in: {self.input_tokens:,}  out: {self.output_tokens:,})"
            f"  |  provider: {self.provider_name}"
        )

    def add_tokens(self, input_t: int, output_t: int) -> None:
        self.input_tokens += input_t
        self.output_tokens += output_t
