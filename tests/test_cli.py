"""CLI smoke tests — run with the fake provider so no network is needed."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from receipts.cli import app

runner = CliRunner()


def test_check_succeeds_with_fake_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RECEIPTS_PROVIDER", "fake")
    result = runner.invoke(app, ["check"])
    assert result.exit_code == 0
    assert "fake" in result.output


def test_check_fails_cleanly_on_bad_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RECEIPTS_PROVIDER", "nonsense")
    result = runner.invoke(app, ["check"])
    assert result.exit_code == 1


def test_ledger_runs_with_empty_db(tmp_path: Path) -> None:
    import receipts.ledger.token_ledger as tl_mod

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(tl_mod, "_DEFAULT_DB_PATH", tmp_path / "ledger.db")
    result = runner.invoke(app, ["ledger"])
    monkeypatch.undo()
    assert result.exit_code == 0
    assert "No LLM calls recorded" in result.output


def test_ama_requires_arguments() -> None:
    result = runner.invoke(app, ["ama"])
    assert result.exit_code != 0


def test_verify_requires_arguments() -> None:
    result = runner.invoke(app, ["verify"])
    assert result.exit_code != 0
