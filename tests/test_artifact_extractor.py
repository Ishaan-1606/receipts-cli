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
