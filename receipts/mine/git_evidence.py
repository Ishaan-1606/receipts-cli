"""Git history evidence — proves what code content can't.

Duration claims ("2 years"), collaboration claims ("team of 5"), and
delivery-volume claims ("shipped 40+ features") are invisible to code
content but provable from commit history. Zero LLM calls; everything is
read from the local repository. If the folder isn't a git repo (or is a
shallow clone with no useful history), the result says so honestly —
never guess.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

_MAX_COMMITS = 5000  # backstop against pathological histories


@dataclass(frozen=True)
class GitEvidence:
    available: bool
    reason: str = ""  # why unavailable, when available is False
    first_commit_date: str = ""  # ISO date
    last_commit_date: str = ""
    active_months: int = 0
    commit_count: int = 0
    contributor_count: int = 0
    contributors: list[str] = field(default_factory=list)
    merge_count: int = 0

    def summary_lines(self) -> list[str]:
        if not self.available:
            return [f"Git history: unavailable ({self.reason})"]
        span = (
            f"{self.first_commit_date} to {self.last_commit_date}"
            f" (~{self.active_months} month(s))"
        )
        return [
            f"Git history: {self.commit_count} commit(s) over {span}",
            f"Contributors: {self.contributor_count}",
            f"Merges: {self.merge_count}",
        ]

    def prompt_facts(self) -> str:
        """Facts formatted for a rewrite prompt."""
        if not self.available:
            return ""
        lines = [
            f"- development span: {self.first_commit_date} to"
            f" {self.last_commit_date} (~{self.active_months} months)",
            f"- {self.commit_count} commits by"
            f" {self.contributor_count} contributor(s)",
        ]
        if self.merge_count:
            lines.append(f"- {self.merge_count} merge commits")
        return "\n".join(lines)


def mine_git_evidence(root: Path) -> GitEvidence:
    """Read commit history from a local repo. Never raises for non-repos."""
    try:
        from git import InvalidGitRepositoryError, NoSuchPathError, Repo
    except ImportError:  # pragma: no cover - GitPython is a hard dep
        return GitEvidence(available=False, reason="GitPython not installed")

    try:
        repo = Repo(root, search_parent_directories=False)
    except (InvalidGitRepositoryError, NoSuchPathError):
        return GitEvidence(available=False, reason="not a git repository")

    try:
        commits = list(repo.iter_commits(max_count=_MAX_COMMITS))
    except Exception as exc:  # empty repo, detached corruption, etc.
        return GitEvidence(available=False, reason=f"no readable history: {exc}")

    if not commits:
        return GitEvidence(available=False, reason="repository has no commits")

    # iter_commits yields newest first.
    newest = commits[0]
    oldest = commits[-1]

    def _date(commit) -> datetime:
        return datetime.fromtimestamp(commit.committed_date, tz=timezone.utc)

    first_date = _date(oldest)
    last_date = _date(newest)
    span_days = max(0, (last_date - first_date).days)
    active_months = max(1, round(span_days / 30.4))

    authors: set[str] = set()
    merge_count = 0
    for c in commits:
        name = (c.author.name or "").strip() or (c.author.email or "unknown")
        authors.add(name)
        if len(c.parents) > 1:
            merge_count += 1

    return GitEvidence(
        available=True,
        first_commit_date=first_date.date().isoformat(),
        last_commit_date=last_date.date().isoformat(),
        active_months=active_months,
        commit_count=len(commits),
        contributor_count=len(authors),
        contributors=sorted(authors),
        merge_count=merge_count,
    )
