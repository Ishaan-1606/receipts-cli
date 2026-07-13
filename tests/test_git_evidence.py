"""Git evidence miner tests — real temp repos, no network."""

from __future__ import annotations

from pathlib import Path

from git import Actor, Repo

from receipts.mine.git_evidence import mine_git_evidence


def _make_repo(root: Path, n_commits: int = 3, authors: int = 2) -> Repo:
    repo = Repo.init(root)
    actors = [Actor(f"Dev {i}", f"dev{i}@example.com") for i in range(authors)]
    for i in range(n_commits):
        f = root / f"file{i}.txt"
        f.write_text(f"content {i}", encoding="utf-8")
        repo.index.add([str(f)])
        actor = actors[i % authors]
        repo.index.commit(f"commit {i}", author=actor, committer=actor)
    return repo


def test_not_a_repo(tmp_path):
    ev = mine_git_evidence(tmp_path)
    assert not ev.available
    assert "not a git repository" in ev.reason


def test_empty_repo_no_commits(tmp_path):
    Repo.init(tmp_path)
    ev = mine_git_evidence(tmp_path)
    assert not ev.available


def test_commit_count_and_contributors(tmp_path):
    _make_repo(tmp_path, n_commits=4, authors=2)

    ev = mine_git_evidence(tmp_path)

    assert ev.available
    assert ev.commit_count == 4
    assert ev.contributor_count == 2
    assert len(ev.contributors) == 2
    assert ev.merge_count == 0


def test_dates_and_span(tmp_path):
    _make_repo(tmp_path, n_commits=2, authors=1)

    ev = mine_git_evidence(tmp_path)

    assert ev.first_commit_date  # ISO date string
    assert ev.last_commit_date
    assert ev.active_months >= 1


def test_summary_lines(tmp_path):
    _make_repo(tmp_path, n_commits=2, authors=1)
    ev = mine_git_evidence(tmp_path)
    lines = ev.summary_lines()
    assert any("commit" in ln for ln in lines)


def test_summary_when_unavailable(tmp_path):
    ev = mine_git_evidence(tmp_path)
    lines = ev.summary_lines()
    assert len(lines) == 1
    assert "unavailable" in lines[0]


def test_prompt_facts_empty_when_unavailable(tmp_path):
    ev = mine_git_evidence(tmp_path)
    assert ev.prompt_facts() == ""


def test_prompt_facts_contains_span(tmp_path):
    _make_repo(tmp_path, n_commits=3, authors=2)
    ev = mine_git_evidence(tmp_path)
    prompt = ev.prompt_facts()
    assert "development span" in prompt
    assert "2 contributor" in prompt
