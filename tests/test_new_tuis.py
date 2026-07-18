"""Constructor/binding tests for the ingest, dossier, and hub TUIs."""

from __future__ import annotations

from pathlib import Path

from receipts.tui.dossier_app import DossierApp
from receipts.tui.hub import HubApp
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


def test_hub_constructs_with_consistent_bindings():
    app = HubApp()
    keys = [b[0] for b in app.BINDINGS]
    # The Phase 21 contract: same keys on every screen of the shell.
    for key in ("d", "r", "l", "g", "q", "question_mark"):
        assert key in keys, f"missing hub binding: {key}"


def test_hub_deep_links_to_requested_screen():
    assert HubApp(start="readiness")._start == "readiness"
    assert HubApp(start="ledger")._start == "ledger"
    assert HubApp(start="dashboard")._start == "dashboard"
    # Unknown screen names fall back to the dashboard, never crash.
    assert HubApp(start="nope")._start == "dashboard"


def test_hub_has_a_screen_per_workflow():
    assert set(HubApp.SCREENS) == {"dashboard", "readiness", "ledger"}


import pytest  # noqa: E402


@pytest.mark.asyncio
async def test_hub_runs_headless_and_switches_screens(tmp_path, monkeypatch):
    """Drive the hub with Textual's pilot: mount, switch d→r→l→d, refresh.

    Empty temp databases and the fake provider — proves every screen renders
    from a cold start without crashing, which is exactly the state a fresh
    install sees.
    """
    import receipts.ledger.token_ledger as ledger_mod
    import receipts.prep.readiness as readiness_mod

    monkeypatch.setattr(readiness_mod, "_DEFAULT_DB_PATH", tmp_path / "readiness.db")
    monkeypatch.setattr(ledger_mod, "_DEFAULT_DB_PATH", tmp_path / "ledger.db")
    monkeypatch.setenv("RECEIPTS_PROVIDER", "fake")

    app = HubApp(start="dashboard")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.screen.SUB_TITLE == "dashboard"

        await pilot.press("r")
        await pilot.pause()
        assert app.screen.SUB_TITLE == "readiness"

        await pilot.press("l")
        await pilot.pause()
        assert app.screen.SUB_TITLE == "ledger"

        await pilot.press("g")  # refresh must not crash on empty data
        await pilot.pause()

        await pilot.press("d")
        await pilot.pause()
        assert app.screen.SUB_TITLE == "dashboard"


@pytest.mark.asyncio
async def test_hub_deep_link_lands_on_readiness(tmp_path, monkeypatch):
    import receipts.ledger.token_ledger as ledger_mod
    import receipts.prep.readiness as readiness_mod

    monkeypatch.setattr(readiness_mod, "_DEFAULT_DB_PATH", tmp_path / "readiness.db")
    monkeypatch.setattr(ledger_mod, "_DEFAULT_DB_PATH", tmp_path / "ledger.db")
    monkeypatch.setenv("RECEIPTS_PROVIDER", "fake")

    app = HubApp(start="readiness")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.screen.SUB_TITLE == "readiness"


@pytest.mark.asyncio
async def test_ingest_app_renders_secret_findings_without_crashing(
    fixture_repo, monkeypatch
):
    """Regression: the TUI's finding formatter must use real SecretFinding
    fields. It used to read `.rule`, a field that never existed — invisible
    on the plain CLI path (which calls report.render() instead) but a hard
    crash here, and only once a scan actually finds something to report.
    """
    from textual.widgets import RichLog

    monkeypatch.setenv("RECEIPTS_PROVIDER", "fake")

    written: list[str] = []
    original_write = RichLog.write

    def _capture(self, content, *args, **kwargs):
        written.append(str(content))
        return original_write(self, content, *args, **kwargs)

    monkeypatch.setattr(RichLog, "write", _capture)

    app = IngestApp(fixture_repo, token_budget=50_000)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()  # let on_mount's run_worker() get scheduled
        await app.workers.wait_for_complete()

    assert any("aws-access-key-id" in line for line in written)
    assert not any("Error" in line for line in written)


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
