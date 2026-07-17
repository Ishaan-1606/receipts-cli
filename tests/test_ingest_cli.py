"""End-to-end ingest CLI test against the fixture repo — offline."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

from typer.testing import CliRunner

from receipts.cli import app

runner = CliRunner()


def test_ingest_reports_tree_secrets_and_artifacts(
    fixture_repo: Path, tmp_path: Path
) -> None:
    env = {
        "RECEIPTS_PROVIDER": "fake",
    }
    with (
        mock.patch.dict("os.environ", env, clear=False),
        mock.patch("receipts.verify.kb.default_kb_dir", return_value=tmp_path / "kb"),
        # Keep the test from writing into the user's real manifest.
        mock.patch(
            "receipts.ingest.manifest._DEFAULT_MANIFEST_PATH",
            tmp_path / "manifest.json",
        ),
    ):
        result = runner.invoke(app, ["ingest", str(fixture_repo)])
    assert result.exit_code == 0, result.output
    assert "calculator.py" in result.output
    assert "env-file" in result.output
    assert "venv-directory" in result.output
    assert "artifact(s)" in result.output


def test_ingest_rejects_missing_folder(tmp_path: Path) -> None:
    result = runner.invoke(app, ["ingest", str(tmp_path / "nope")])
    assert result.exit_code == 1


def test_ingest_stores_in_kb_with_fake_provider(
    fixture_repo: Path, tmp_path: Path
) -> None:
    env = {
        "RECEIPTS_PROVIDER": "fake",
    }
    with (
        mock.patch.dict("os.environ", env, clear=False),
        mock.patch("receipts.verify.kb.default_kb_dir", return_value=tmp_path / "kb"),
        mock.patch(
            "receipts.ingest.manifest._DEFAULT_MANIFEST_PATH",
            tmp_path / "manifest.json",
        ),
    ):
        result = runner.invoke(app, ["ingest", str(fixture_repo)])
    assert result.exit_code == 0, result.output
    assert "Knowledge base:" in result.output
    # Phase 18B sync summary: everything is new on a first ingest.
    assert "new" in result.output
    assert "0 stale removed" in result.output
