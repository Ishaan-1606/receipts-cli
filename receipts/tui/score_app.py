"""Textual TUI for the ATS scoring & comparison flow.

Full-screen dashboard: dimension scores with visual bars, bullet analysis,
optional before/after comparison, and statistical confidence intervals.
"""

from __future__ import annotations

from pathlib import Path

from textual.app import App, ComposeResult
from textual.widgets import DataTable, Footer, Header, RichLog, TabbedContent, TabPane

from receipts.tui.widgets.status_bar import StatusBar


class ScoreApp(App):
    """Full-screen TUI for ATS resume scoring."""

    TITLE = "Receipts"
    SUB_TITLE = "ATS score"

    CSS = """
    #score-log {
        height: 1fr;
    }
    #bullet-table {
        height: 1fr;
    }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
        ("s", "show_tab('score-pane')", "Scores"),
        ("b", "show_tab('bullets-pane')", "Bullets"),
        ("l", "show_tab('log-pane')", "Log"),
    ]

    def __init__(
        self,
        resume_path: Path,
        jd_path: Path,
        *,
        compare_path: Path | None = None,
        show_stats: bool = False,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.resume_path = resume_path
        self.jd_path = jd_path
        self.compare_path = compare_path
        self.show_stats = show_stats

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(id="main-area"):
            with TabPane("Scores", id="score-pane"):
                yield RichLog(id="score-log", markup=True, wrap=True)
            with TabPane("Bullets", id="bullets-pane"):
                yield DataTable(id="bullet-table")
            with TabPane("Log", id="log-pane"):
                yield RichLog(id="activity-log", markup=True, wrap=True)
        yield StatusBar(id="status-bar")
        yield Footer()

    def on_mount(self) -> None:
        bt = self.query_one("#bullet-table", DataTable)
        bt.add_columns("Bullet", "Section", "Action Verb", "Has Number", "Words")
        bt.cursor_type = "row"
        bt.zebra_stripes = True

        self.run_worker(self._run_score, thread=True)

    async def _run_score(self) -> None:
        score_log = self.query_one("#score-log", RichLog)
        activity = self.query_one("#activity-log", RichLog)
        bt = self.query_one("#bullet-table", DataTable)
        status = self.query_one("#status-bar", StatusBar)

        from receipts.ats.scorer import score_tex_file

        activity.write("[bold]Starting ATS scoring...[/bold]")

        if not self.resume_path.is_file():
            activity.write(f"[red]Resume not found: {self.resume_path}[/red]")
            return
        if not self.jd_path.is_file():
            activity.write(f"[red]JD file not found: {self.jd_path}[/red]")
            return

        jd_text = self.jd_path.read_text(encoding="utf-8")

        status.status_text = "Scoring resume..."
        activity.write(
            f"Scoring [bold]{self.resume_path.name}[/bold] against [bold]{self.jd_path.name}[/bold]..."
        )

        result = score_tex_file(self.resume_path, jd_text)

        activity.write(f"  Composite: {result.composite:.1f}/100")
        activity.write(f"  Bullets analyzed: {len(result.bullet_scores)}")

        # --- Render dimension scores ---
        score_log.write("")
        score_log.write(f"[bold]ATS Score: {result.composite:.1f}/100[/bold]")
        score_log.write("")

        for dim in result.dimensions:
            filled = dim.score // 5
            empty = 20 - filled

            if dim.score >= 70:
                color = "green"
            elif dim.score >= 40:
                color = "yellow"
            else:
                color = "red"

            bar = f"[{color}]{'█' * filled}[/{color}]{'░' * empty}"
            score_log.write(f"  {dim.name:<22} {dim.score:>3}/100  {bar}")
            score_log.write(f"    [dim]{_escape(dim.detail)}[/dim]")
            score_log.write("")

        score_log.write(f"  [dim]Bullets analyzed: {len(result.bullet_scores)}[/dim]")

        # --- Populate bullet table ---
        for bs in result.bullet_scores:
            verb_str = "[green]Yes[/green]" if bs.has_action_verb else "[red]No[/red]"
            num_str = "[green]Yes[/green]" if bs.has_number else "[red]No[/red]"
            text = bs.text[:80] + "..." if len(bs.text) > 80 else bs.text
            self.call_from_thread(
                bt.add_row, text, bs.section, verb_str, num_str, str(bs.word_count)
            )

        # --- Comparison ---
        if self.compare_path:
            status.status_text = "Comparing..."
            activity.write("")
            activity.write(
                f"Comparing against [bold]{self.compare_path.name}[/bold]..."
            )

            if not self.compare_path.is_file():
                activity.write(
                    f"[red]Comparison file not found: {self.compare_path}[/red]"
                )
            else:
                from receipts.ats.comparator import compare_tex_files

                report = compare_tex_files(self.resume_path, self.compare_path, jd_text)

                score_log.write("")
                score_log.write("[bold]━━━ Before / After Comparison ━━━[/bold]")
                score_log.write("")
                score_log.write(
                    f"  Composite: {report.before.composite:.1f} → "
                    f"{report.after.composite:.1f} "
                )

                if report.improved:
                    score_log.write(
                        f"  [bold green]Improved by {report.composite_delta:+.1f} points[/bold green]"
                    )
                else:
                    score_log.write(
                        f"  [bold yellow]Changed by {report.composite_delta:+.1f} points[/bold yellow]"
                    )

                score_log.write("")

                for d in report.deltas:
                    if d.delta > 0:
                        color = "green"
                        arrow = "▲"
                    elif d.delta < 0:
                        color = "red"
                        arrow = "▼"
                    else:
                        color = "dim"
                        arrow = "─"

                    score_log.write(
                        f"  [{color}]{arrow} {d.name:<22} "
                        f"{d.before:>3} → {d.after:>3}  ({d.delta:+d})[/{color}]"
                    )

                activity.write(f"  Composite delta: {report.composite_delta:+.1f}")

                # --- Statistical analysis ---
                if self.show_stats:
                    status.status_text = "Computing statistics..."
                    from receipts.ats.stats import compute_improvement

                    improvement = compute_improvement(report.before, report.after)

                    score_log.write("")
                    score_log.write("[bold]━━━ Statistical Analysis ━━━[/bold]")
                    score_log.write("")

                    sig_color = "green" if improvement.significant else "yellow"
                    score_log.write(
                        f"  Significant: [{sig_color}]"
                        f"{'Yes' if improvement.significant else 'No'}[/{sig_color}]"
                    )
                    score_log.write(
                        f"  Bullets: {improvement.n_bullets_before} → "
                        f"{improvement.n_bullets_after}"
                    )
                    score_log.write("")

                    for ci, name in [
                        (improvement.keyword_match_ci, "Keyword match"),
                        (improvement.action_verbs_ci, "Action verbs"),
                        (improvement.quantification_ci, "Quantification"),
                    ]:
                        if ci:
                            score_log.write(
                                f"  {name:<18} {ci.mean:+.2f} "
                                f"\\[{ci.lower:+.2f}, {ci.upper:+.2f}] "
                                f"({int(ci.confidence * 100)}% CI, n={ci.n_samples})"
                            )

                    activity.write(
                        f"  Significant: {'Yes' if improvement.significant else 'No'}"
                    )

        status.status_text = "Done"
        activity.write("")
        activity.write("[bold green]Scoring complete.[/bold green]")

    def action_show_tab(self, tab_id: str) -> None:
        tc = self.query_one("#main-area", TabbedContent)
        tc.active = tab_id


def _escape(text: str) -> str:
    return text.replace("[", "\\[")
