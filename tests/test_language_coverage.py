"""Phase 20 tests — extraction parity across mainstream languages.

Same test shape for every language: a fixture file must yield a REAL
definition-level artifact (kind != "file"), and a claim that is true of the
fixture must reach the LLM with that evidence — the flip from
"Unsupported for lack of evidence" to a genuine verdict.

On Windows these exercise the regex fallback (tree-sitter is disabled
there), which is exactly the path shipped users on this platform get.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from receipts.ingest.artifact_extractor import extract_artifacts
from receipts.ingest.scanner import scan
from receipts.llm.fake_provider import FakeProvider
from receipts.resume.claim_extractor import Claim
from receipts.verify.kb import KnowledgeBase
from receipts.verify.verifier import verify_claim


def chars4(text: str) -> int:
    return max(1, len(text) // 4)


# (filename, source, expected artifact name, expected kind)
LANGUAGE_FIXTURES = {
    "java": (
        "UserService.java",
        "package app;\nimport java.util.List;\n\n"
        "public class UserService {\n"
        "    public List<String> findAll() { return null; }\n"
        "}\n",
        "UserService",
        "class",
    ),
    "kotlin": (
        "processor.kt",
        "package app\nimport java.util.*\n\n"
        "fun processData(x: Int): Int {\n    return x * 2\n}\n",
        "processData",
        "function",
    ),
    "go": (
        "server.go",
        'package main\nimport "fmt"\n\n'
        "func NewServer(port int) int {\n    fmt.Println(port)\n"
        "    return port\n}\n",
        "NewServer",
        "function",
    ),
    "rust": (
        "lib.rs",
        "use std::collections::HashMap;\n\n" "pub fn run_job() -> i32 {\n    42\n}\n",
        "run_job",
        "function",
    ),
    "c": (
        "util.c",
        "#include <stdio.h>\n\n"
        "int add_numbers(int a, int b) {\n    return a + b;\n}\n",
        "add_numbers",
        "function",
    ),
    "cpp": (
        "engine.cpp",
        "#include <vector>\n\n" "class Engine {\n public:\n  void start();\n};\n",
        "Engine",
        "class",
    ),
    "csharp": (
        "UserService.cs",
        "using System;\n\nnamespace App {\n"
        "    public class UserService {\n"
        '        public string FindAll() { return ""; }\n'
        "    }\n}\n",
        "UserService",
        "class",
    ),
    "php": (
        "service.php",
        "<?php\nnamespace App;\n\n"
        "class UserService {\n"
        "    public function findAll(): array { return []; }\n"
        "}\n",
        "UserService",
        "class",
    ),
    "ruby": (
        "service.rb",
        "require 'json'\n\nclass UserService\n" "  def find_all\n    []\n  end\nend\n",
        "UserService",
        "class",
    ),
    "swift": (
        "job.swift",
        "import Foundation\n\n" "func runJob() -> Int {\n    return 42\n}\n",
        "runJob",
        "function",
    ),
}


@pytest.mark.parametrize(
    "language", sorted(LANGUAGE_FIXTURES), ids=sorted(LANGUAGE_FIXTURES)
)
def test_definition_level_extraction(language: str, tmp_path: Path) -> None:
    """Parity assertion: real definition artifacts, not a whole-file excerpt."""
    filename, source, expected_name, expected_kind = LANGUAGE_FIXTURES[language]
    (tmp_path / filename).write_text(source, encoding="utf-8")

    result = scan(tmp_path)
    extraction = extract_artifacts(
        tmp_path, result.files, token_budget=None, count_tokens=chars4
    )

    by_name = {a.name: a for a in extraction.artifacts}
    assert expected_name in by_name, (
        f"{language}: no definition-level artifact extracted —"
        f" got {sorted(by_name)}"
    )
    artifact = by_name[expected_name]
    assert artifact.kind == expected_kind
    assert artifact.language == language  # not the "text" fallback label
    assert artifact.kind != "file"


@pytest.mark.parametrize(
    "language", sorted(LANGUAGE_FIXTURES), ids=sorted(LANGUAGE_FIXTURES)
)
def test_claim_reaches_llm_with_real_evidence(language: str, tmp_path: Path) -> None:
    """The flip test: with definition-level evidence in the KB, a true claim
    gets judged by the LLM instead of dying as evidence-free Unsupported."""
    filename, source, expected_name, _ = LANGUAGE_FIXTURES[language]
    (tmp_path / filename).write_text(source, encoding="utf-8")

    result = scan(tmp_path)
    extraction = extract_artifacts(
        tmp_path, result.files, token_budget=None, count_tokens=chars4
    )
    provider = FakeProvider(
        responses=[json.dumps({"verdict": "verified", "explanation": "shown"})]
    )
    kb = KnowledgeBase(tmp_path / "kb")
    kb.add_artifacts(extraction.artifacts, provider, source="fixture")

    claim = Claim(
        section="Projects",
        entry_heading="Fixture",
        bullet_text=f"Implemented {expected_name} in {language}.",
        claim_type="technology",
        value=expected_name,
        snippet=f"Implemented {expected_name}",
        section_type="project",
    )
    verdict = verify_claim(claim, kb, provider, distance_threshold=2.0)

    assert verdict.llm_used, f"{language}: claim never reached the LLM"
    assert verdict.verdict == "verified"
    assert any(expected_name == e.name for e in verdict.evidence)


def test_fallback_excerpt_skips_import_boilerplate(tmp_path: Path) -> None:
    """Unsupported-language files excerpt logic, not the import block."""
    imports = "\n".join(f"import very.long.package.path{i};" for i in range(40))
    body = "actual business logic starts here\nmore logic\n"
    (tmp_path / "Main.scala").write_text(imports + "\n\n" + body, encoding="utf-8")

    result = scan(tmp_path)
    extraction = extract_artifacts(
        tmp_path, result.files, token_budget=None, count_tokens=chars4
    )

    assert len(extraction.artifacts) == 1
    art = extraction.artifacts[0]
    assert art.kind == "file"
    assert "actual business logic" in art.code
    assert art.start_line > 40  # the import block was skipped


def test_fallback_keeps_markdown_titles(tmp_path: Path) -> None:
    """The skip is narrow: a README's title must never be skipped."""
    (tmp_path / "README.md").write_text(
        "# My Project\n\nThis project does things.\n", encoding="utf-8"
    )
    result = scan(tmp_path)
    extraction = extract_artifacts(
        tmp_path, result.files, token_budget=None, count_tokens=chars4
    )
    assert "# My Project" in extraction.artifacts[0].code
