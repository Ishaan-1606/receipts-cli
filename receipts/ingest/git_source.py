"""Clone a git repo to a temporary directory for ingestion.

Windows facts verified against the installed GitPython 3.1.50: the clone's
``.git/objects/pack`` files are read-only (plain ``shutil.rmtree`` fails with
WinError 5) and mmap'd pack handles keep files locked until ``repo.close()``
runs. ``git.util.rmtree`` handles the read-only case, so cleanup is always
``repo.close()`` then ``git.util.rmtree``.

Phase 19: remote repos are first-class. A URL gets a durable KB identity
(``kb_dir_for_url``) derived from its canonical form — the same URL always
maps to the same KB directory, so re-ingesting reuses the incremental sync
instead of orphaning a new KB per clone. Private HTTPS repos authenticate
via the ``GITHUB_TOKEN`` env var (BYOK-style: read at clone time, injected
into the URL for that one process, never stored, and scrubbed from every
error message).
"""

from __future__ import annotations

import hashlib
import os
import re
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


def canonical_git_url(url: str) -> str:
    """Reduce a git URL to a canonical ``host/owner/repo`` form.

    ``https://github.com/Owner/Repo.git``, ``git@github.com:Owner/Repo`` and
    ``https://github.com/Owner/Repo/`` all canonicalize identically, so they
    share one KB. Credentials embedded in the URL are stripped — they must
    never leak into KB names or the manifest.
    """
    s = url.strip().rstrip("/")
    if s.endswith(".git"):
        s = s[: -len(".git")]
    if s.startswith("git@"):
        host_path = s[len("git@") :].replace(":", "/", 1)
    else:
        for prefix in ("ssh://git@", "https://", "http://", "ssh://", "file://"):
            if s.startswith(prefix):
                host_path = s[len(prefix) :]
                break
        else:
            host_path = s
    first, sep, rest = host_path.partition("/")
    if "@" in first:  # user:token@host — drop the credentials
        first = first.rsplit("@", 1)[-1]
    host_path = f"{first.lower()}{sep}{rest}"
    return "/".join(p for p in host_path.split("/") if p)


def repo_slug(url: str) -> str:
    """Short human label for a repo URL — ``owner/repo`` where possible."""
    parts = canonical_git_url(url).split("/")
    return "/".join(parts[-2:]) if len(parts) >= 3 else parts[-1]


def kb_dir_for_url(url: str) -> Path:
    """Durable per-URL KB directory under ``~/.receipts/kb/``.

    Keyed by the canonical URL, not the (random) clone directory — the same
    repo always resolves to the same KB, which is what lets verify/ama/
    dossier find it again and lets re-ingest hit the incremental sync.
    """
    canon = canonical_git_url(url)
    short_hash = hashlib.sha256(canon.encode()).hexdigest()[:8]
    safe_slug = re.sub(r"[^A-Za-z0-9._-]", "_", repo_slug(url))
    return Path.home() / ".receipts" / "kb" / f"{safe_slug}_{short_hash}"


def _with_token(url: str, token: str) -> str:
    """Inject a token into an HTTPS clone URL (no-op otherwise).

    Only applies when the URL carries no credentials already. The result is
    used solely as the clone argument — never logged, never stored.
    """
    if not token or not url.startswith("https://"):
        return url
    rest = url[len("https://") :]
    if "@" in rest.split("/", 1)[0]:
        return url  # URL already carries credentials — leave it alone
    return f"https://x-access-token:{token}@{rest}"


def _scrub(text: str, token: str) -> str:
    """Remove a token from text destined for the terminal or an exception."""
    return text.replace(token, "***") if token else text


@contextmanager
def cloned_repo(
    url: str,
    *,
    branch: str | None = None,
    full_history: bool = False,
) -> Iterator[Path]:
    """Clone ``url`` into a temp dir, yield its path, always clean up.

    Shallow (depth=1) by default — verification only needs the current tree.
    ``full_history=True`` clones everything so git-history evidence (commit
    timespan, contributors) works on remote repos too. ``branch`` selects a
    branch or tag. A ``GITHUB_TOKEN`` env var, when present, authenticates
    HTTPS clones of private repos.
    """
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    clone_url = _with_token(url, token)

    kwargs: dict = {"env": {"GIT_TERMINAL_PROMPT": "0"}}  # fail fast, no prompts
    if not full_history:
        kwargs["depth"] = 1
    if branch:
        kwargs["branch"] = branch

    tmp = Path(tempfile.mkdtemp(prefix="receipts-clone-"))
    repo = None
    try:
        try:
            repo = Repo.clone_from(clone_url, tmp, **kwargs)
        except GitCommandNotFound as exc:
            raise ReceiptsError(
                "The `git` executable was not found. Install git from"
                " https://git-scm.com/downloads and try again."
            ) from exc
        except GitCommandError as exc:
            stderr = _scrub((exc.stderr or "").strip(), token)
            hint = ""
            if not token and url.startswith("https://"):
                hint = (
                    "\n  Private repo? Set GITHUB_TOKEN=<personal access token>"
                    " and retry (the token is read from the environment, never"
                    " stored)."
                )
            raise ReceiptsError(
                f"Could not clone '{url}'.\n"
                f"  Check the URL and that you have access. git said:\n"
                f"{stderr}{hint}"
            ) from None  # never chain the raw exception — it embeds the URL+token
        yield tmp
    finally:
        if repo is not None:
            repo.close()  # release mmap'd pack handles so Windows can delete
        _git_rmtree(tmp)
