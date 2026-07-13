"""Clone a git repo to a temporary directory for ingestion.

Windows facts verified against the installed GitPython 3.1.50: the clone's
``.git/objects/pack`` files are read-only (plain ``shutil.rmtree`` fails with
WinError 5) and mmap'd pack handles keep files locked until ``repo.close()``
runs. ``git.util.rmtree`` handles the read-only case, so cleanup is always
``repo.close()`` then ``git.util.rmtree``.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from git import Repo
from git.exc import GitCommandError, GitCommandNotFound
from git.util import rmtree as _git_rmtree  # NOT `git.index.util` — see module doc

from receipts.errors import ReceiptsError

_GIT_URL_PREFIXES = ("http://", "https://", "git@", "ssh://", "file://")


def looks_like_git_url(source: str) -> bool:
    """Heuristic: is this ingest source a git URL rather than a local folder?"""
    return source.startswith(_GIT_URL_PREFIXES) or source.endswith(".git")


@contextmanager
def cloned_repo(url: str) -> Iterator[Path]:
    """Shallow-clone ``url`` into a temp dir, yield its path, always clean up."""
    tmp = Path(tempfile.mkdtemp(prefix="receipts-clone-"))
    repo = None
    try:
        try:
            repo = Repo.clone_from(
                url,
                tmp,
                depth=1,  # shallow — we only need the current tree, not history
                env={"GIT_TERMINAL_PROMPT": "0"},  # fail fast, never prompt
            )
        except GitCommandNotFound as exc:
            raise ReceiptsError(
                "The `git` executable was not found. Install git from"
                " https://git-scm.com/downloads and try again."
            ) from exc
        except GitCommandError as exc:
            stderr = (exc.stderr or "").strip()
            raise ReceiptsError(
                f"Could not clone '{url}'.\n"
                f"  Check the URL and that you have access. git said:\n{stderr}"
            ) from exc
        yield tmp
    finally:
        if repo is not None:
            repo.close()  # release mmap'd pack handles so Windows can delete
        _git_rmtree(tmp)
