"""tree-sitter based extraction of key code artifacts within a token budget.

API facts verified against the installed tree-sitter 0.26.0 and
tree-sitter-language-pack 1.12.2: parsers come from
``tree_sitter.Parser(get_language(name))`` (the pack's own ``get_parser``
returns an incompatible native class), ``parse()`` requires bytes, and
decorated Python defs appear as ``decorated_definition`` wrapping the actual
``function_definition``/``class_definition``.

Every artifact's code is redacted with the secrets scanner before it leaves
this module — content headed for the knowledge base must never carry a
credential. Budget overruns are counted and reported, never silent.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import tree_sitter
from tree_sitter_language_pack import get_language

from receipts.ingest import scanner
from receipts.ingest.secrets_scanner import redact

_EXTENSION_LANGUAGES = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
}

_PY_DEF_TYPES = {"function_definition": "function", "class_definition": "class"}
_JS_DEF_TYPES = {
    "function_declaration": "function",
    "class_declaration": "class",
    "interface_declaration": "interface",
}

#: Fallback excerpt size for files without tree-sitter support (README, config).
_FALLBACK_MAX_LINES = 100


@dataclass(frozen=True)
class Artifact:
    rel_path: str
    language: str  # "python", "javascript", ... or "text" for fallbacks
    kind: str  # "function" | "class" | "interface" | "file"
    name: str
    start_line: int  # 1-based
    end_line: int
    code: str
    token_estimate: int


@dataclass
class ExtractionResult:
    budget: int
    artifacts: list[Artifact] = field(default_factory=list)
    used_tokens: int = 0
    dropped_over_budget: int = 0
    redaction_count: int = 0


_parsers: dict[str, tree_sitter.Parser] = {}


def _parser_for(language: str) -> tree_sitter.Parser:
    if language not in _parsers:
        _parsers[language] = tree_sitter.Parser(get_language(language))
    return _parsers[language]


def _node_name(node: tree_sitter.Node) -> str:
    name_node = node.child_by_field_name("name")
    if name_node is not None and name_node.text is not None:
        return name_node.text.decode("utf-8", errors="replace")
    return "<anonymous>"


def _definition_nodes(
    root: tree_sitter.Node, language: str
) -> list[tuple[str, str, tree_sitter.Node]]:
    """Yield (kind, name, node) for top-level defs; node spans decorators/export."""
    defs: list[tuple[str, str, tree_sitter.Node]] = []
    kind_map = _PY_DEF_TYPES if language == "python" else _JS_DEF_TYPES
    for outer in root.named_children:
        inner = outer
        if language == "python" and outer.type == "decorated_definition":
            definition = outer.child_by_field_name("definition")
            if definition is not None:
                inner = definition
        elif language != "python" and outer.type == "export_statement":
            wrapped = next(
                (c for c in outer.named_children if c.type in kind_map), None
            )
            if wrapped is not None:
                inner = wrapped
        kind = kind_map.get(inner.type)
        if kind is not None:
            defs.append((kind, _node_name(inner), outer))
    return defs


def _ts_code_artifacts(
    rel_path: str, language: str, text: str
) -> list[tuple[str, str, int, int, str]]:
    """tree-sitter extraction — may crash on Windows with large batches."""
    source = text.encode("utf-8")
    tree = _parser_for(language).parse(source)
    results = []
    for kind, name, node in _definition_nodes(tree.root_node, language):
        code = source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")
        results.append(
            (kind, name, node.start_point.row + 1, node.end_point.row + 1, code)
        )
    return results


_PY_DEF_RE = re.compile(
    r"^(?P<deco>(?:@\w[\w.]*(?:\(.*?\))?\s*\n)*)?"
    r"^(?P<kw>(?:async\s+)?def|class)\s+(?P<name>\w+)",
    re.MULTILINE,
)
_JS_DEF_RE = re.compile(
    r"^(?:export\s+(?:default\s+)?)?(?P<kw>function|class|interface)"
    r"\s+(?P<name>\w+)",
    re.MULTILINE,
)

_KIND_MAP = {
    "def": "function",
    "async def": "function",
    "class": "class",
    "function": "function",
    "interface": "interface",
}


def _regex_code_artifacts(
    rel_path: str, language: str, text: str
) -> list[tuple[str, str, int, int, str]]:
    """Regex-based fallback that never crashes. Less precise than tree-sitter
    but catches top-level functions/classes reliably."""
    pattern = _PY_DEF_RE if language == "python" else _JS_DEF_RE
    matches = list(pattern.finditer(text))
    if not matches:
        return []
    results = []
    for i, m in enumerate(matches):
        kw = m.group("kw").strip()
        name = m.group("name")
        kind = _KIND_MAP.get(kw, "function")
        start_line = text[: m.start()].count("\n") + 1
        if i + 1 < len(matches):
            end_pos = matches[i + 1].start()
        else:
            end_pos = len(text)
        end_line = text[:end_pos].count("\n") + 1
        code = text[m.start() : end_pos].rstrip()
        results.append((kind, name, start_line, end_line, code))
    return results


import platform as _platform  # noqa: E402  (deliberately after the fallback defs)

_USE_TREE_SITTER = _platform.system() != "Windows"


def _code_artifacts(
    rel_path: str, language: str, text: str
) -> list[tuple[str, str, int, int, str]]:
    """Extract code artifacts. Uses tree-sitter on Linux/macOS, regex on
    Windows (tree-sitter-language-pack has native crashes on Windows when
    parsing many files sequentially)."""
    if _USE_TREE_SITTER:
        try:
            return _ts_code_artifacts(rel_path, language, text)
        except Exception:
            pass
    return _regex_code_artifacts(rel_path, language, text)


def _fallback_artifact(rel_path: str, text: str) -> tuple[str, str, int, int, str]:
    lines = text.splitlines()
    excerpt = "\n".join(lines[:_FALLBACK_MAX_LINES])
    name = rel_path.rsplit("/", 1)[-1]
    return ("file", name, 1, min(len(lines), _FALLBACK_MAX_LINES) or 1, excerpt)


def extract_artifacts(
    root: Path,
    files: Sequence[scanner.ScannedFile],
    *,
    token_budget: int,
    count_tokens: Callable[[str], int] | None = None,
) -> ExtractionResult:
    """Extract artifacts from text files, greedily filling the token budget.

    Artifacts that don't fit the remaining budget are dropped and counted —
    the caller must surface ``dropped_over_budget`` to the user.
    """
    if count_tokens is None:
        from receipts.llm.token_estimate import estimate_tokens

        count_tokens = estimate_tokens

    result = ExtractionResult(budget=token_budget)
    for file in files:
        if not file.is_text:
            continue
        text = scanner.read_text(root, file.rel_path)
        if not text.strip():
            continue

        suffix = "." + file.rel_path.rsplit(".", 1)[-1] if "." in file.rel_path else ""
        language = _EXTENSION_LANGUAGES.get(suffix)
        raw: list[tuple[str, str, int, int, str]] = []
        if language is not None:
            try:
                raw = _code_artifacts(file.rel_path, language, text)
            except Exception:
                raw = []
        if not raw:
            # Unsupported language, parse failure, or a script with no
            # top-level defs — keep an excerpt rather than dropping the file.
            raw = [_fallback_artifact(file.rel_path, text)]
            language = language or "text"

        for kind, name, start_line, end_line, code in raw:
            clean_code, redactions = redact(code)
            result.redaction_count += redactions
            tokens = count_tokens(clean_code)
            if result.used_tokens + tokens > token_budget:
                result.dropped_over_budget += 1
                continue
            result.used_tokens += tokens
            result.artifacts.append(
                Artifact(
                    rel_path=file.rel_path,
                    language=language,
                    kind=kind,
                    name=name,
                    start_line=start_line,
                    end_line=end_line,
                    code=clean_code,
                    token_estimate=tokens,
                )
            )
    return result
