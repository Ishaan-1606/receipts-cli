"""Textual TUI for the dossier flow — verify, build, preview the study doc."""

from __future__ import annotations

from pathlib import Path

from textual.app import App, ComposeResult
from textual.widgets import Footer, Header, Markdown, RichLog, TabbedContent, TabPane

from receipts.tui.widgets.status_bar import StatusBar


class DossierApp(App):
    """Full-screen dossier builder with an in-app markdown preview."""

    TITLE = "Receipts"
    SUB_TITLE = "defense dossier"

    CSS = """
    #dossier-preview {
        height: 1fr;
        padding: 0 1;
    }
    #activity-log {
        height: 1fr;
    }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("p", "show_tab('preview-pane')", "Preview"),
        ("l", "show_tab('log-pane')", "Log"),
    ]

    def __init__(
        self,
        resume_path: Path,
        source_path: Path,
        *,
        threshold: float = 0.5,
        sections: list[str] | None = None,
        entries: list[str] | None = None,
        output_path: Path | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.resume_path = resume_path
        self.source_path = source_path
        self.threshold = threshold
        self.sections = sections
        self.entries = entries
        self.output_path = output_path or Path("dossier.md")

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(id="main-area"):
            with TabPane("Preview", id="preview-pane"):
                yield Markdown("*Building dossier...*", id="dossier-preview")
            with TabPane("Log", id="log-pane"):
                yield RichLog(id="activity-log", markup=True, wrap=True)
        yield StatusBar(id="status-bar")
        yield Footer()

    def on_mount(self) -> None:
        self.run_worker(self._run_dossier, thread=True)

    async def _run_dossier(self) -> None:
        log = self.query_one("#activity-log", RichLog)
        status = self.query_one("#status-bar", StatusBar)
        preview = self.query_one("#dossier-preview", Markdown)

        from datetime import date

        from receipts.config import load_settings
        from receipts.llm.factory import get_provider
        from receipts.prep.dossier import build_dossier, render_markdown
        from receipts.prep.readiness import ReadinessStore
        from receipts.resume.claim_extractor import extract_claims
        from receipts.resume.tex_parser import parse_file
        from receipts.verify.kb import KnowledgeBase, default_kb_dir
        from receipts.verify.verifier import verify_claims

        settings = load_settings()
        try:
            provider = get_provider(settings, verify=True)
        except Exception as exc:
            log.write(f"[red]Provider error: {exc}[/red]")
            status.status_text = "Error — provider"
            return

        status.provider_name = provider.name
        if hasattr(provider, "wait_callback"):

            def _on_wait(reason: str, wait: int) -> None:
                status.status_text = f"Rate-limited — waiting {wait}s..."
                log.write(f"[yellow]{reason} — waiting {wait}s...[/yellow]")

            provider.wait_callback = _on_wait

        kb = KnowledgeBase(default_kb_dir(self.source_path))
        if kb.count() == 0:
            log.write(
                "[red]Knowledge base is empty. Run 'receipts ingest' first.[/red]"
            )
            status.status_text = "Error — empty KB"
            return

        status.status_text = "Parsing resume..."
        resume = parse_file(self.resume_path)
        claims = extract_claims(resume, sections=self.sections, entries=self.entries)
        log.write(f"Claims: {len(claims)}")

        status.status_text = "Verifying claims..."
        log.write(f"Verifying {len(claims)} claim(s)...")
        try:
            results = verify_claims(
                claims,
                kb,
                provider,
                distance_threshold=self.threshold,
                batch=provider.name != "ollama",
            )
        except Exception as exc:
            log.write(f"[red]Verification failed: {exc}[/red]")
            status.status_text = "Error — verification"
            return

        store = ReadinessStore()
        try:
            weak_spots = store.weak_spots()
        finally:
            store.close()
        if weak_spots:
            log.write(f"Including {len(weak_spots)} weak spot(s) from past sessions.")

        log.write("")
        log.write("[bold]Building dossier (one LLM call per bullet)...[/bold]")

        def _progress(done: int, total: int) -> None:
            status.status_text = f"Dossier bullet {done}/{total}..."
            log.write(f"  bullet {done}/{total}")

        try:
            entries_built = build_dossier(
                results, provider, weak_spots=weak_spots, on_progress=_progress
            )
        except Exception as exc:
            log.write(f"[red]Dossier build failed: {exc}[/red]")
            status.status_text = "Error — dossier"
            return

        doc = render_markdown(
            entries_built,
            resume_name=resume.name,
            source_name=self.source_path.name,
            generated=date.today().isoformat(),
        )
        self.output_path.write_text(doc, encoding="utf-8")

        self.call_from_thread(preview.update, doc)

        log.write("")
        log.write(f"[bold green]Dossier written: {self.output_path}[/bold green]")
        log.write(f"  Bullets covered: {len(entries_built)}")
        log.write("[dim]Press p to read it here, or open the .md file.[/dim]")
        status.status_text = "Done"

    def action_show_tab(self, tab_id: str) -> None:
        tc = self.query_one("#main-area", TabbedContent)
        tc.active = tab_id
