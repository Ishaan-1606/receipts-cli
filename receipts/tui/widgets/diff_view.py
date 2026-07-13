"""Diff view showing original vs rewritten resume bullets."""

from __future__ import annotations

from textual.widgets import RichLog

from receipts.verify.rewriter import RewriteResult


class DiffView(RichLog):
    """RichLog that shows original / rewritten bullet pairs."""

    DEFAULT_CSS = """
    DiffView {
        height: 1fr;
    }
    """

    def __init__(self, **kwargs) -> None:
        super().__init__(markup=True, wrap=True, **kwargs)

    def add_rewrite(self, rw: RewriteResult) -> None:
        self.write("")
        self.write("[bold]ORIGINAL:[/bold]")
        self.write(f"  [red]{_escape(rw.original)}[/red]")
        self.write("[bold]REWRITTEN:[/bold]")
        self.write(f"  [green]{_escape(rw.rewritten)}[/green]")
        self.write(f"  [dim]{_escape(rw.explanation)}[/dim]")
        self.write("─" * 60)

    def show_no_rewrites(self) -> None:
        self.write("")
        msg = "All bullets are backed by code — no rewrites needed."
        self.write(f"[green]{msg}[/green]")


def _escape(text: str) -> str:
    return text.replace("[", "\\[")
