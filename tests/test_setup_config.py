"""Setup wizard config tests — user-level ~/.receipts/.env handling."""

from __future__ import annotations

from unittest import mock

from typer.testing import CliRunner

import receipts.config as config_mod
from receipts.cli import _write_global_config, app

runner = CliRunner()


def test_write_global_config_creates_file(tmp_path, monkeypatch):
    target = tmp_path / ".receipts" / ".env"
    monkeypatch.setattr(config_mod, "GLOBAL_CONFIG_PATH", target)

    _write_global_config({"RECEIPTS_PROVIDER": "gemini", "GEMINI_API_KEY": "k123"})

    content = target.read_text(encoding="utf-8")
    assert "RECEIPTS_PROVIDER=gemini" in content
    assert "GEMINI_API_KEY=k123" in content


def test_write_global_config_updates_existing_keys(tmp_path, monkeypatch):
    target = tmp_path / ".env"
    target.write_text(
        "RECEIPTS_PROVIDER=ollama\nCUSTOM_SETTING=keep-me\n", encoding="utf-8"
    )
    monkeypatch.setattr(config_mod, "GLOBAL_CONFIG_PATH", target)

    _write_global_config({"RECEIPTS_PROVIDER": "gemini"})

    content = target.read_text(encoding="utf-8")
    assert "RECEIPTS_PROVIDER=gemini" in content
    assert "RECEIPTS_PROVIDER=ollama" not in content
    assert "CUSTOM_SETTING=keep-me" in content  # unrelated lines preserved


def test_global_config_is_loaded_as_fallback(tmp_path, monkeypatch):
    """~/.receipts/.env fills in what the environment doesn't set."""
    target = tmp_path / ".env"
    target.write_text("RECEIPTS_TEST_SENTINEL=from-global\n", encoding="utf-8")
    monkeypatch.setattr(config_mod, "GLOBAL_CONFIG_PATH", target)
    monkeypatch.delenv("RECEIPTS_TEST_SENTINEL", raising=False)

    import os

    config_mod.load_settings()  # triggers the dotenv cascade

    assert os.environ.get("RECEIPTS_TEST_SENTINEL") == "from-global"
    monkeypatch.delenv("RECEIPTS_TEST_SENTINEL", raising=False)


def _cleanup_setup_env(monkeypatch) -> None:
    """load_settings() dotenv-loads into the real process env — undo it."""
    for key in ("RECEIPTS_PROVIDER", "GEMINI_API_KEY", "RECEIPTS_EMBED_PROVIDER"):
        monkeypatch.delenv(key, raising=False)


def test_setup_gemini_defaults_to_ollama_embeddings(tmp_path, monkeypatch):
    """Answering 'y' to the embed-provider prompt avoids the dimension-
    mismatch bug: a ChromaDB collection is locked to whichever embedding
    model first wrote to it, so Gemini chat + Gemini embeddings on a
    collection previously embedded via Ollama throws InvalidArgumentError.
    """
    target = tmp_path / ".env"
    monkeypatch.setattr(config_mod, "GLOBAL_CONFIG_PATH", target)

    fake_provider = mock.Mock()
    fake_provider.name = "gemini"
    with mock.patch("receipts.llm.factory.get_provider", return_value=fake_provider):
        result = runner.invoke(app, ["setup"], input="2\ntest-key-123\ny\n")

    _cleanup_setup_env(monkeypatch)
    assert result.exit_code == 0, result.output
    content = target.read_text(encoding="utf-8")
    assert "RECEIPTS_PROVIDER=gemini" in content
    assert "GEMINI_API_KEY=test-key-123" in content
    assert "RECEIPTS_EMBED_PROVIDER=ollama" in content


def test_setup_gemini_can_decline_ollama_embeddings(tmp_path, monkeypatch):
    target = tmp_path / ".env"
    monkeypatch.setattr(config_mod, "GLOBAL_CONFIG_PATH", target)

    fake_provider = mock.Mock()
    fake_provider.name = "gemini"
    with mock.patch("receipts.llm.factory.get_provider", return_value=fake_provider):
        result = runner.invoke(app, ["setup"], input="2\ntest-key-123\nn\n")

    _cleanup_setup_env(monkeypatch)
    assert result.exit_code == 0, result.output
    content = target.read_text(encoding="utf-8")
    assert "RECEIPTS_PROVIDER=gemini" in content
    assert "RECEIPTS_EMBED_PROVIDER" not in content
