"""Textual TUI for the ingest flow — scan, secrets, extract, embed."""

from __future__ import annotations

from pathlib import Path

from textual.app import App, ComposeResult
from textual.widgets import Footer, Header, ProgressBar, RichLog

from receipts.tui.widgets.status_bar import StatusBar


class IngestApp(App):
    """Full-screen ingest: live log + embedding progress bar."""

    TITLE = "Receipts"
    SUB_TITLE = "codebase ingest"

    CSS = """
    #ingest-log {
        height: 1fr;
    }
    #embed-progress {
        dock: bottom;
        height: 1;
        margin: 0 2;
    }
    """

    BINDINGS = [("q", "quit", "Quit")]

    def __init__(
        self,
        source_path: Path,
        *,
        token_budget: int | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.source_path = source_path
        self.token_budget = token_budget

    def compose(self) -> ComposeResult:
        yield Header()
        yield RichLog(id="ingest-log", markup=True, wrap=True)
        yield ProgressBar(id="embed-progress", show_eta=False)
        yield StatusBar(id="status-bar")
        yield Footer()

    def on_mount(self) -> None:
        self.run_worker(self._run_ingest, thread=True)

    async def _run_ingest(self) -> None:
        log = self.query_one("#ingest-log", RichLog)
        status = self.query_one("#status-bar", StatusBar)
        progress = self.query_one("#embed-progress", ProgressBar)

        from receipts.config import load_settings
        from receipts.ingest import artifact_extractor, scanner, secrets_scanner
        from receipts.llm.factory import get_provider
        from receipts.verify.kb import KnowledgeBase, default_kb_dir

        log.write(f"[bold]Ingesting {self.source_path}[/bold]")

        # --- Scan ---
        status.status_text = "Scanning..."
        result = scanner.scan(self.source_path)
        log.write(
            f"Scanned {len(result.files)} file(s)" f" ({len(result.text_files)} text)."
        )
        if result.skipped_dirs:
            log.write(f"Skipped dependency dirs: {', '.join(result.skipped_dirs)}")
        if result.ignored_count:
            log.write(f"{result.ignored_count} entries excluded by .gitignore.")

        # --- Secrets scan (always before anything leaves the machine) ---
        status.status_text = "Scanning for secrets..."
        report = secrets_scanner.SecretsReport(
            findings=secrets_scanner.flag_special_paths(
                [f.rel_path for f in result.files], result.venv_dirs
            )
        )
        for file in result.text_files:
            report.findings.extend(
                secrets_scanner.scan_text(
                    file.rel_path,
                    scanner.read_text(self.source_path, file.rel_path),
                )
            )
        if report.findings:
            color = "red" if report.has_high_severity else "yellow"
            log.write(
                f"[{color}]Secrets scan: {len(report.findings)} finding(s)[/{color}]"
            )
            for finding in report.findings[:10]:
                log.write(f"  [dim]{finding.rule}: {finding.rel_path}[/dim]")
        else:
            log.write("[green]Secrets scan: clean.[/green]")

        # --- Extract ---
        status.status_text = "Extracting artifacts..."
        extraction = artifact_extractor.extract_artifacts(
            self.source_path, result.files, token_budget=self.token_budget
        )
        budget_label = (
            f"auto {extraction.budget:,}"
            if extraction.auto_budget
            else f"{extraction.budget:,}"
        )
        log.write(
            f"Extracted {len(extraction.artifacts)} artifact(s),"
            f" ~{extraction.used_tokens:,} tokens (budget {budget_label})."
        )
        if extraction.dropped_over_budget:
            log.write(
                f"[yellow]{extraction.dropped_over_budget} artifact(s)"
                f" (~{extraction.dropped_tokens:,} tokens) dropped over budget"
                " — raise --budget to include them.[/yellow]"
            )
        if extraction.redaction_count:
            log.write(
                f"{extraction.redaction_count} likely secret(s) redacted"
                " from artifact content."
            )

        if not extraction.artifacts:
            log.write("[yellow]No artifacts to store.[/yellow]")
            status.status_text = "Done (nothing to store)"
            return

        # --- Provider + embed ---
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
        total = len(extraction.artifacts)
        log.write("")
        log.write(f"[bold]Syncing {total} artifact(s) via '{provider.name}'...[/bold]")
        self.call_from_thread(progress.update, total=total, progress=0)

        def _on_progress(done: int, _total: int) -> None:
            # _total is the number being embedded (changed artifacts only),
            # which can be smaller than the corpus on a re-ingest.
            self.call_from_thread(progress.update, total=_total, progress=done)
            status.status_text = f"Embedding {done}/{_total}..."

        try:
            stats = kb.sync_artifacts(
                extraction.artifacts,
                provider,
                source=self.source_path.resolve().name,
                on_progress=_on_progress,
            )
        except Exception as exc:
            log.write(f"[red]Embedding failed: {exc}[/red]")
            status.status_text = "Error — embedding"
            return

        if stats.embedded == 0:
            self.call_from_thread(progress.update, total=total, progress=total)

        log.write("")
        log.write(
            f"[bold green]Knowledge base: {stats.added} new,"
            f" {stats.changed} changed, {stats.unchanged} unchanged,"
            f" {stats.removed} stale removed — {kb.count()} total.[/bold green]"
        )
        log.write("[dim]Next: receipts tui <resume.tex> <this folder>[/dim]")
        status.status_text = "Done"
