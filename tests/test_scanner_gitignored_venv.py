"""A properly gitignored venv is the CORRECT setup — it must not be flagged."""

from __future__ import annotations

from pathlib import Path

from receipts.ingest.scanner import scan


def test_gitignored_venv_is_not_flagged(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text(".venv/\n.env\n", encoding="utf-8")
    venv = tmp_path / ".venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text("home = /usr\n", encoding="utf-8")
    (tmp_path / ".env").write_text("KEY=value\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("x = 1\n", encoding="utf-8")

    result = scan(tmp_path)
    assert result.venv_dirs == []  # ignored venv is fine, not a finding
    assert ".env" not in {f.rel_path for f in result.files}  # ignored -> excluded
    assert {f.rel_path for f in result.files} == {".gitignore", "main.py"}
