"""Setup wizard config tests — user-level ~/.receipts/.env handling."""

from __future__ import annotations

import receipts.config as config_mod
from receipts.cli import _write_global_config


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
