"""Scanner behavior against the dynamically built fixture repo."""

from __future__ import annotations

from pathlib import Path

from receipts.ingest.scanner import read_text, scan


def rel_paths(result) -> set[str]:
    return {f.rel_path for f in result.files}


def test_respects_gitignore(fixture_repo: Path) -> None:
    result = scan(fixture_repo)
    paths = rel_paths(result)
    assert "debug.log" not in paths
    assert "ignored_dir/hidden.txt" not in paths
    assert result.ignored_count >= 2


def test_finds_source_files_and_env(fixture_repo: Path) -> None:
    result = scan(fixture_repo)
    paths = rel_paths(result)
    assert "src/calculator.py" in paths
    assert "src/app.js" in paths
    assert "README.md" in paths
    # .env is NOT gitignored in the fixture, so the scanner must surface it
    # (the secrets scanner is what flags it).
    assert ".env" in paths


def test_skips_git_dir_and_detects_venv(fixture_repo: Path) -> None:
    result = scan(fixture_repo)
    paths = rel_paths(result)
    assert not any(p.startswith(".git/") for p in paths)
    assert not any("site-packages" in p for p in paths)
    assert result.venv_dirs == [".venv"]


def test_detects_venv_by_pyvenv_cfg_even_with_odd_name(tmp_path: Path) -> None:
    (tmp_path / "my_environment").mkdir()
    (tmp_path / "my_environment" / "pyvenv.cfg").write_text(
        "home = /usr\n", encoding="utf-8"
    )
    (tmp_path / "main.py").write_text("x = 1\n", encoding="utf-8")
    result = scan(tmp_path)
    assert result.venv_dirs == ["my_environment"]


def test_binary_files_classified(fixture_repo: Path) -> None:
    result = scan(fixture_repo)
    by_path = {f.rel_path: f for f in result.files}
    assert by_path["data.bin"].is_text is False
    assert by_path["src/calculator.py"].is_text is True


def test_render_tree_lists_files_ascii_only(fixture_repo: Path) -> None:
    result = scan(fixture_repo)
    tree = result.render_tree()
    assert "calculator.py" in tree
    assert "[binary]" in tree
    assert tree.isascii()


def test_read_text_roundtrip(fixture_repo: Path) -> None:
    text = read_text(fixture_repo, "src/calculator.py")
    assert "def add(" in text
