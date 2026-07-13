"""DataTable displaying claims with their verification verdicts."""

from __future__ import annotations

from textual.widgets import DataTable

from receipts.verify.verifier import VerificationResult

_VERDICT_STYLE = {
    "verified": "[green]verified[/green]",
    "plausible": "[yellow]plausible[/yellow]",
    "unsupported": "[red]unsupported[/red]",
}


class ClaimsTable(DataTable):
    """Table showing each claim, its type, verdict, and explanation.

    Narrow terminals truncate the explanation column — selecting a row
    (Enter/click) surfaces the FULL claim, bullet, explanation, and
    evidence in the Log tab via ``result_at``.
    """

    DEFAULT_CSS = """
    ClaimsTable {
        height: 1fr;
    }
    """

    def on_mount(self) -> None:
        self.add_columns("Type", "Value", "Verdict", "Section", "Explanation")
        self.cursor_type = "row"
        self.zebra_stripes = True
        self._results: list[VerificationResult] = []

    def add_result(self, result: VerificationResult) -> None:
        self._results.append(result)
        styled = _VERDICT_STYLE.get(result.verdict, result.verdict)
        self.add_row(
            result.claim.claim_type,
            result.claim.value,
            styled,
            result.claim.section,
            result.explanation[:80],
        )

    def result_at(self, row_index: int) -> VerificationResult | None:
        if 0 <= row_index < len(self._results):
            return self._results[row_index]
        return None
