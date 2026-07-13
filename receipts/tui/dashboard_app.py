"""Textual dashboard — provider status, token spend, interview readiness."""

from __future__ import annotations

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Footer, Header, RichLog


class DashboardApp(App):
    """One screen for the state of everything: provider, ledger, readiness."""

    TITLE = "Receipts"
    SUB_TITLE = "dashboard"

    CSS = """
    #provider-panel, #ledger-panel {
        height: 1fr;
        border: solid $primary;
        margin: 0 1;
    }
    #readiness-panel {
        height: 1fr;
        border: solid $primary;
        margin: 0 1;
    }
    .panel-row {
        height: 1fr;
    }
    """

    BINDINGS = [("q", "quit", "Quit"), ("r", "refresh", "Refresh")]

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical():
            with Horizontal(classes="panel-row"):
                yield RichLog(id="provider-panel", markup=True, wrap=True)
                yield RichLog(id="ledger-panel", markup=True, wrap=True)
            yield RichLog(id="readiness-panel", markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        self.run_worker(self._load, thread=True)

    def action_refresh(self) -> None:
        for panel_id in ("provider-panel", "ledger-panel", "readiness-panel"):
            self.query_one(f"#{panel_id}", RichLog).clear()
        self.run_worker(self._load, thread=True)

    async def _load(self) -> None:
        self._load_provider()
        self._load_ledger()
        self._load_readiness()

    def _load_provider(self) -> None:
        panel = self.query_one("#provider-panel", RichLog)
        panel.write("[bold]Provider[/bold]")
        panel.write("")

        from receipts.config import load_settings
        from receipts.llm.factory import get_provider

        settings = load_settings()
        panel.write(f"Configured: {settings.provider}")
        try:
            provider = get_provider(settings, verify=True)
        except Exception as exc:
            panel.write(f"[red]{exc}[/red]")
            return

        chat_model = getattr(provider, "chat_model", None)
        embed_model = getattr(provider, "embed_model", None)
        embed_via = getattr(provider, "embed_provider_name", None)
        if chat_model:
            panel.write(f"Chat model:  {chat_model}")
        if embed_model:
            suffix = f" (via {embed_via})" if embed_via else ""
            panel.write(f"Embed model: {embed_model}{suffix}")
        panel.write("[green]Connected ✓[/green]")

    def _load_ledger(self) -> None:
        panel = self.query_one("#ledger-panel", RichLog)
        panel.write("[bold]Token ledger (lifetime)[/bold]")
        panel.write("")

        from receipts.ledger.token_ledger import TokenLedger

        tl = TokenLedger()
        try:
            lt = tl.lifetime_summary()
        finally:
            tl.close()

        if lt.call_count == 0:
            panel.write("No LLM calls recorded yet.")
            return
        panel.write(f"Sessions:      {lt.session_count}")
        panel.write(f"LLM calls:     {lt.call_count}")
        panel.write(f"Input tokens:  {lt.total_input:,}")
        panel.write(f"Output tokens: {lt.total_output:,}")
        panel.write(f"Est. cost:     ${lt.total_cost:.4f}")

    def _load_readiness(self) -> None:
        panel = self.query_one("#readiness-panel", RichLog)
        panel.write("[bold]Interview readiness[/bold]")
        panel.write("")

        from datetime import datetime

        from receipts.prep.readiness import ReadinessStore, readiness_delta

        store = ReadinessStore()
        try:
            sessions = store.sessions()
            weakest = store.weakest_section()
        finally:
            store.close()

        if not sessions:
            panel.write("No saved interview sessions yet — run 'receipts ama'.")
            return

        for s in sessions[-5:]:
            when = datetime.fromtimestamp(s.timestamp).strftime("%Y-%m-%d %H:%M")
            panel.write(
                f"{when}  {s.resume_name[:20]:<20}"
                f" {s.held_rounds}/{s.total_rounds} held up ({s.ratio:.0%})"
            )

        delta = readiness_delta(sessions)
        if delta:
            latest, previous = delta
            change = (latest - previous) * 100
            color = "green" if change >= 0 else "red"
            panel.write("")
            panel.write(
                f"[{color}]Trend: {previous:.0%} → {latest:.0%}"
                f" ({change:+.0f} pts)[/{color}]"
            )

        if weakest and weakest.ratio < 1.0:
            panel.write("")
            panel.write(
                f"[yellow]Drill next: {weakest.section}"
                f" ({weakest.held}/{weakest.total} held up)[/yellow]"
            )
