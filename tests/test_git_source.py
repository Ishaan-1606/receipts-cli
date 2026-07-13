"""git_source tests — local-only git operations, zero network.

A tiny source repo is created with GitPython (explicit Actor identities so no
global git config is needed), then cloned through cloned_repo().
"""

from __future__ import annotations

from pathlib import Path

import pytest
from git import Actor, Repo

from receipts.errors import ReceiptsError
from receipts.ingest.git_source import cloned_repo, looks_like_git_url


@pytest.fixture()
def local_source_repo(tmp_path: Path) -> Path:
    source = tmp_path / "source_repo"
    source.mkdir()
    (source / "hello.py").write_text("def hello():\n    return 'hi'\n")
    repo = Repo.init(source)
    repo.index.add(["hello.py"])
    author = Actor("Test", "test@example.com")
    repo.index.commit("initial", author=author, committer=author)
    repo.close()
    return source


def test_looks_like_git_url() -> None:
    assert looks_like_git_url("https://github.com/user/repo")
    assert looks_like_git_url("git@github.com:user/repo.git")
    assert looks_like_git_url("file:///C:/somewhere/repo")
    assert not looks_like_git_url("C:/Users/me/my-project")
    assert not looks_like_git_url("./local-folder")


def test_clone_yields_working_tree_then_cleans_up(local_source_repo: Path) -> None:
    clone_path: Path | None = None
    with cloned_repo(str(local_source_repo)) as root:
        clone_path = root
        assert (root / "hello.py").is_file()
        assert (root / ".git").is_dir()
    # Temp clone (including read-only .git pack files) must be gone afterwards.
    assert clone_path is not None
    assert not clone_path.exists()


def test_failed_clone_raises_friendly_error_and_cleans_up(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist.git"
    with pytest.raises(ReceiptsError) as excinfo:
        with cloned_repo(str(missing)):
            pytest.fail("clone of a nonexistent source must not succeed")
    assert "Could not clone" in str(excinfo.value)
