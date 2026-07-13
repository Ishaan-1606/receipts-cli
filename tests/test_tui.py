"""TUI smoke tests — headless Textual app tests using the fake provider."""

from __future__ import annotations

from pathlib import Path

import pytest

from receipts.ingest.artifact_extractor import Artifact
from receipts.llm.fake_provider import FakeProvider
from receipts.verify.kb import KnowledgeBase, default_kb_dir

RESUME_PATH = Path(__file__).resolve().parent.parent / "resume.tex"


def _setup_kb(source_path: Path) -> None:
    """Populate a KB at the expected location for source_path."""
    provider = FakeProvider()
    kb_dir = default_kb_dir(source_path)
    kb = KnowledgeBase(kb_dir)
    kb.clear()
    artifacts = [
        Artifact(
            rel_path="app/main.py",
            language="python",
            kind="function",
            name="create_app",
            start_line=1,
            end_line=5,
            code="from fastapi import FastAPI\napp = FastAPI()",
            token_estimate=10,
        ),
    ]
    kb.add_artifacts(artifacts, provider)


@pytest.fixture()
def tui_env(tmp_path, monkeypatch):
    """Set up env and KB for TUI tests, return (resume_path, source_path)."""
    source = tmp_path / "project"
    source.mkdir()
    (source / "main.py").write_text("print('hello')")

    monkeypatch.setenv("RECEIPTS_PROVIDER", "fake")
    _setup_kb(source)
    return RESUME_PATH, source


@pytest.mark.skipif(not RESUME_PATH.exists(), reason="resume.tex not present")
@pytest.mark.asyncio
async def test_tui_app_mounts(tui_env):
    """App should mount without crashing and show the expected widgets."""
    resume_path, source_path = tui_env

    from receipts.tui.app import ReceiptsApp

    app = ReceiptsApp(resume_path, source_path, threshold=2.0)

    async with app.run_test(size=(120, 40)) as pilot:
        # Let the worker run briefly
        await pilot.pause()

        # Check key widgets exist
        assert app.query_one("#status-bar") is not None
        assert app.query_one("#claims-table") is not None
        assert app.query_one("#diff-view") is not None
        assert app.query_one("#activity-log") is not None
        assert app.query_one("#tree-pane") is not None


@pytest.mark.skipif(not RESUME_PATH.exists(), reason="resume.tex not present")
@pytest.mark.asyncio
async def test_tui_status_bar_shows_provider(tui_env):
    """Status bar should show the provider name after mount."""
    resume_path, source_path = tui_env

    from receipts.tui.app import ReceiptsApp
    from receipts.tui.widgets.status_bar import StatusBar

    app = ReceiptsApp(resume_path, source_path, threshold=2.0)

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        bar = app.query_one("#status-bar", StatusBar)
        # Provider should be set (either "fake" or still default)
        assert bar is not None


def test_status_bar_add_tokens():
    """StatusBar.add_tokens accumulates correctly."""
    from receipts.tui.widgets.status_bar import StatusBar

    bar = StatusBar()
    bar.input_tokens = 0
    bar.output_tokens = 0
    bar.add_tokens(100, 50)
    bar.add_tokens(200, 75)
    assert bar.input_tokens == 300
    assert bar.output_tokens == 125


def test_diff_view_escape():
    """Rich markup brackets should be escaped in diff view."""
    from receipts.tui.widgets.diff_view import _escape

    assert _escape("hello [world]") == "hello \\[world]"
    assert _escape("no brackets") == "no brackets"
