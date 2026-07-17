"""Artifact extractor tests — offline; token counting is injected so results
don't depend on tiktoken (which downloads its encoding on first use)."""

from __future__ import annotations

from pathlib import Path

from receipts.ingest.artifact_extractor import extract_artifacts
from receipts.ingest.scanner import scan
from tests.conftest import FAKE_AWS_KEY


def chars4(text: str) -> int:
    return max(1, len(text) // 4)


def extract(fixture_repo: Path, budget: int = 1_000_000):
    result = scan(fixture_repo)
    return extract_artifacts(
        fixture_repo, result.files, token_budget=budget, count_tokens=chars4
    )


def by_name(extraction) -> dict[str, object]:
    return {a.name: a for a in extraction.artifacts}


def test_extracts_python_function_and_class(fixture_repo: Path) -> None:
    artifacts = by_name(extract(fixture_repo))
    add = artifacts["add"]
    assert add.kind == "function"
    assert add.language == "python"
    assert add.rel_path == "src/calculator.py"
    assert "return a + b" in add.code
    assert add.start_line == 4  # after the module docstring and blank lines

    calculator = artifacts["Calculator"]
    assert calculator.kind == "class"
    assert "accumulate" in calculator.code


def test_extracts_javascript_definitions(fixture_repo: Path) -> None:
    artifacts = by_name(extract(fixture_repo))
    assert artifacts["greet"].kind == "function"
    assert artifacts["greet"].language == "javascript"
    assert artifacts["Greeter"].kind == "class"


def test_unsupported_files_get_file_excerpt(fixture_repo: Path) -> None:
    artifacts = by_name(extract(fixture_repo))
    readme = artifacts["README.md"]
    assert readme.kind == "file"
    assert "Fixture project" in readme.code


def test_binary_files_are_not_extracted(fixture_repo: Path) -> None:
    extraction = extract(fixture_repo)
    assert all(a.rel_path != "data.bin" for a in extraction.artifacts)


def test_token_budget_drops_are_counted_never_silent(fixture_repo: Path) -> None:
    generous = extract(fixture_repo)
    assert generous.dropped_over_budget == 0

    tiny = extract(fixture_repo, budget=30)
    assert tiny.dropped_over_budget > 0
    assert len(tiny.artifacts) < len(generous.artifacts)
    assert tiny.used_tokens <= 30


def test_secrets_are_redacted_from_artifact_content(fixture_repo: Path) -> None:
    extraction = extract(fixture_repo)
    assert extraction.redaction_count >= 1
    for artifact in extraction.artifacts:
        assert FAKE_AWS_KEY not in artifact.code


def test_python_script_without_defs_still_yields_excerpt(tmp_path: Path) -> None:
    (tmp_path / "script.py").write_text('print("hello")\n', encoding="utf-8")
    result = scan(tmp_path)
    extraction = extract_artifacts(
        tmp_path, result.files, token_budget=10_000, count_tokens=chars4
    )
    assert len(extraction.artifacts) == 1
    assert extraction.artifacts[0].kind == "file"


# ---------------------------------------------------------------------------
# Phase 18A — auto budget & importance allocation
# ---------------------------------------------------------------------------


def test_auto_budget_keeps_whole_corpus(fixture_repo: Path) -> None:
    result = scan(fixture_repo)
    extraction = extract_artifacts(
        fixture_repo, result.files, token_budget=None, count_tokens=chars4
    )
    assert extraction.auto_budget
    assert extraction.dropped_over_budget == 0
    assert extraction.used_tokens == extraction.corpus_tokens
    assert extraction.budget == extraction.corpus_tokens


def test_over_budget_prefers_code_over_file_excerpts(tmp_path: Path) -> None:
    # Under the old greedy walk-order allocation, the alphabetically-first
    # big README ate the whole budget. Importance allocation must keep the
    # parsed function and drop the excerpt instead.
    (tmp_path / "AAA_README.md").write_text("filler " * 400, encoding="utf-8")
    (tmp_path / "zzz_module.py").write_text(
        "def core_logic():\n    return 42\n", encoding="utf-8"
    )
    result = scan(tmp_path)
    extraction = extract_artifacts(
        tmp_path, result.files, token_budget=50, count_tokens=chars4
    )

    kept_kinds = {a.kind for a in extraction.artifacts}
    assert "function" in kept_kinds
    assert extraction.dropped_over_budget >= 1
    assert extraction.dropped_by_dir.get(".", 0) >= 1
    assert extraction.dropped_tokens > 0


def test_over_budget_spreads_across_top_dirs(tmp_path: Path) -> None:
    # Two equally-sized functions per directory; a budget that fits two must
    # take one from EACH top-level dir, not both from the first.
    for d in ("aaa", "bbb"):
        (tmp_path / d).mkdir()
        for i in range(2):
            (tmp_path / d / f"m{i}.py").write_text(
                f"def {d}_fn_{i}():\n    return '{'x' * 80}'\n",
                encoding="utf-8",
            )
    result = scan(tmp_path)
    one_fn_tokens = (
        extract_artifacts(
            tmp_path, result.files, token_budget=None, count_tokens=chars4
        )
        .artifacts[0]
        .token_estimate
    )

    extraction = extract_artifacts(
        tmp_path,
        result.files,
        token_budget=one_fn_tokens * 2,
        count_tokens=chars4,
    )

    assert len(extraction.artifacts) == 2
    kept_dirs = {a.rel_path.split("/", 1)[0] for a in extraction.artifacts}
    assert kept_dirs == {"aaa", "bbb"}
    assert extraction.dropped_over_budget == 2
    assert extraction.dropped_by_dir == {"aaa": 1, "bbb": 1}
