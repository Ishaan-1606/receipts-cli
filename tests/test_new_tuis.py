"""Constructor/binding tests for the ingest, dossier, and dashboard TUIs."""

from __future__ import annotations

from pathlib import Path

from receipts.tui.dashboard_app import DashboardApp
from receipts.tui.dossier_app import DossierApp
from receipts.tui.ingest_app import IngestApp


def test_ingest_app_constructs(tmp_path):
    app = IngestApp(tmp_path, token_budget=50_000)
    assert app.source_path == tmp_path
    assert app.token_budget == 50_000
    assert "q" in [b[0] for b in app.BINDINGS]


def test_dossier_app_constructs(tmp_path):
    resume = tmp_path / "resume.tex"
    resume.write_text("x", encoding="utf-8")
    app = DossierApp(
        resume,
        tmp_path,
        entries=["one more light"],
        output_path=tmp_path / "d.md",
    )
    assert app.entries == ["one more light"]
    assert app.output_path == tmp_path / "d.md"
    keys = [b[0] for b in app.BINDINGS]
    assert "p" in keys and "l" in keys and "q" in keys


def test_dossier_app_default_output(tmp_path):
    resume = tmp_path / "resume.tex"
    resume.write_text("x", encoding="utf-8")
    app = DossierApp(resume, tmp_path)
    assert app.output_path == Path("dossier.md")


def test_dashboard_app_constructs():
    app = DashboardApp()
    keys = [b[0] for b in app.BINDINGS]
    assert "q" in keys and "r" in keys


def test_claims_table_result_lookup():
    """Row selection maps back to the full verification result."""
    from receipts.resume.claim_extractor import Claim
    from receipts.tui.widgets.claims_table import ClaimsTable
    from receipts.verify.verifier import VerificationResult

    table = ClaimsTable()
    table._results = []  # on_mount hasn't run outside an app
    result = VerificationResult(
        claim=Claim(
            section="Projects",
            entry_heading="X",
            bullet_text="Built things.",
            claim_type="technology",
            value="FastAPI",
            snippet="s",
        ),
        verdict="verified",
        explanation="e" * 200,  # longer than any truncation
    )
    table._results.append(result)

    assert table.result_at(0) is result
    assert table.result_at(1) is None
    assert table.result_at(-1) is None
