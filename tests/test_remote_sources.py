"""Phase 19 tests — durable remote-KB identity, manifest, tokens, JD-by-URL.

All offline: clone tests use local file:// repos, JD fetch tests feed HTML
straight into the parser or monkeypatch urlopen. No network, no keys.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from receipts.errors import ReceiptsError
from receipts.ingest.git_source import (
    _scrub,
    _with_token,
    canonical_git_url,
    cloned_repo,
    kb_dir_for_url,
    looks_like_git_url,
    repo_slug,
)
from receipts.ingest.manifest import known_aliases, lookup_source, record_source
from receipts.verify.jd_fetch import fetch_jd_text, html_to_text

# ---------------------------------------------------------------------------
# 19A — URL canonicalization & durable KB identity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/Owner/Repo",
        "https://github.com/Owner/Repo.git",
        "https://github.com/Owner/Repo/",
        "git@github.com:Owner/Repo.git",
        "ssh://git@github.com/Owner/Repo",
        "https://user:tok3n@github.com/Owner/Repo.git",
    ],
)
def test_equivalent_urls_share_one_canonical_form(url: str) -> None:
    assert canonical_git_url(url) == "github.com/Owner/Repo"


def test_canonical_never_contains_credentials() -> None:
    canon = canonical_git_url("https://user:s3cret@github.com/o/r.git")
    assert "s3cret" not in canon
    assert canon == "github.com/o/r"


def test_repo_slug_owner_repo() -> None:
    assert repo_slug("https://github.com/pallets/flask.git") == "pallets/flask"


def test_kb_dir_for_url_is_stable_and_shared() -> None:
    d1 = kb_dir_for_url("https://github.com/o/repo")
    d2 = kb_dir_for_url("git@github.com:o/repo.git")
    assert d1 == d2  # every spelling of the same repo → the same KB
    assert d1.parent == Path.home() / ".receipts" / "kb"
    assert "o_repo_" in d1.name


def test_looks_like_git_url_scheme_forms() -> None:
    assert looks_like_git_url("https://github.com/a/b")
    assert looks_like_git_url("git@github.com:a/b.git")
    assert not looks_like_git_url(r"C:\Users\HP\Desktop\project")


# ---------------------------------------------------------------------------
# 19A — manifest
# ---------------------------------------------------------------------------


def test_manifest_roundtrip(tmp_path: Path) -> None:
    mf = tmp_path / "manifest.json"
    record_source(
        "github.com/o/repo",
        Path.home() / ".receipts" / "kb" / "o_repo_12345678",
        alias="o/repo",
        kind="remote",
        manifest_path=mf,
    )

    by_source = lookup_source("github.com/o/repo", manifest_path=mf)
    by_alias = lookup_source("o/repo", manifest_path=mf)
    by_alias_ci = lookup_source("O/REPO", manifest_path=mf)

    assert by_source is not None and by_source.kind == "remote"
    assert by_alias is not None and by_alias.kb_dir == by_source.kb_dir
    assert by_alias_ci is not None
    assert lookup_source("unknown", manifest_path=mf) is None
    assert known_aliases(manifest_path=mf) == ["o/repo"]


def test_manifest_alias_collision_prefers_newest(tmp_path: Path) -> None:
    mf = tmp_path / "manifest.json"
    record_source(
        "old/source", tmp_path / "kb_old", alias="proj", kind="local", manifest_path=mf
    )
    record_source(
        "new/source", tmp_path / "kb_new", alias="proj", kind="local", manifest_path=mf
    )

    hit = lookup_source("proj", manifest_path=mf)
    assert hit is not None
    assert hit.kb_dir == str(tmp_path / "kb_new")


def test_manifest_survives_corruption(tmp_path: Path) -> None:
    mf = tmp_path / "manifest.json"
    mf.write_text("not json {{{", encoding="utf-8")
    assert lookup_source("anything", manifest_path=mf) is None
    # And recording over a corrupt file works rather than crashing.
    record_source("x", tmp_path / "kb", alias="x", kind="local", manifest_path=mf)
    assert lookup_source("x", manifest_path=mf) is not None


# ---------------------------------------------------------------------------
# 19B — tokens, branches, history depth
# ---------------------------------------------------------------------------


def test_token_injected_only_into_bare_https() -> None:
    assert (
        _with_token("https://github.com/o/r.git", "tok")
        == "https://x-access-token:tok@github.com/o/r.git"
    )
    # Never for ssh, never when credentials are already present, never empty.
    assert _with_token("git@github.com:o/r.git", "tok") == "git@github.com:o/r.git"
    assert (
        _with_token("https://u:p@github.com/o/r", "tok") == "https://u:p@github.com/o/r"
    )
    assert _with_token("https://github.com/o/r", "") == "https://github.com/o/r"


def test_scrub_removes_token_from_error_text() -> None:
    assert "tok3n" not in _scrub("fatal: https://x-access-token:tok3n@x/y", "tok3n")
    assert _scrub("no token here", "") == "no token here"


def _make_local_repo(path: Path, commits: int) -> str:
    """git init + N commits; returns a file:// URL suitable for cloning."""
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    for opt in ("user.email", "test@test.local"), ("user.name", "Test"):
        subprocess.run(["git", "-C", str(path), "config", *opt], check=True)
    for i in range(commits):
        (path / f"f{i}.txt").write_text(f"content {i}", encoding="utf-8")
        subprocess.run(["git", "-C", str(path), "add", "-A"], check=True)
        subprocess.run(
            ["git", "-C", str(path), "commit", "-q", "-m", f"c{i}"], check=True
        )
    return "file:///" + path.as_posix()


def test_clone_default_is_shallow_full_history_flag_restores_it(
    tmp_path: Path,
) -> None:
    url = _make_local_repo(tmp_path / "repo", commits=3)

    from git import Repo

    with cloned_repo(url) as clone:
        shallow = len(list(Repo(clone).iter_commits()))
    with cloned_repo(url, full_history=True) as clone:
        full = len(list(Repo(clone).iter_commits()))

    assert shallow == 1  # depth=1 erases history (the Phase 12B blind spot)
    assert full == 3  # --full-history restores it


def test_clone_error_is_friendly_and_scrubbed(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "supersecret")
    with pytest.raises(ReceiptsError) as err:
        with cloned_repo("https://localhost:1/does/not/exist.git"):
            pass
    assert "supersecret" not in str(err.value)
    assert "Could not clone" in str(err.value)


# ---------------------------------------------------------------------------
# 19C — JD by URL
# ---------------------------------------------------------------------------


def test_html_to_text_strips_markup_and_scripts() -> None:
    html = """
    <html><head><title>t</title><script>var x = "hidden";</script>
    <style>.a{color:red}</style></head>
    <body><h1>Software Engineer</h1>
    <p>We need <b>Python</b> and FastAPI experience.</p>
    <noscript>enable js</noscript></body></html>
    """
    text = html_to_text(html)
    assert "Software Engineer" in text
    assert "Python" in text
    assert "hidden" not in text
    assert "color:red" not in text
    assert "enable js" not in text


def test_fetch_rejects_non_http_url() -> None:
    with pytest.raises(ReceiptsError) as err:
        fetch_jd_text("ftp://example.com/jd")
    assert "--jd" in str(err.value)


def test_fetch_bot_block_gives_fallback_instruction(monkeypatch) -> None:
    import urllib.error
    import urllib.request

    def _blocked(*args, **kwargs):
        raise urllib.error.HTTPError("u", 403, "Forbidden", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", _blocked)
    with pytest.raises(ReceiptsError) as err:
        fetch_jd_text("https://www.linkedin.com/jobs/view/123")
    assert "blocking automated access" in str(err.value)
    assert "--jd" in str(err.value)


def test_fetch_nearly_empty_page_fails_loudly(monkeypatch) -> None:
    import io
    import urllib.request

    class _Resp(io.BytesIO):
        headers = type(
            "H", (), {"get_content_charset": staticmethod(lambda: "utf-8")}
        )()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *a, **k: _Resp(b"<html><body><div id='app'></div></body></html>"),
    )
    with pytest.raises(ReceiptsError) as err:
        fetch_jd_text("https://jobs.example.com/spa-page")
    assert "almost no text" in str(err.value)
