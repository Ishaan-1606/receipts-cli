"""Tree-style structural scan of a local folder.

Respects the repo's root ``.gitignore`` (nested .gitignore files are a known,
documented limitation for now), always skips ``.git`` and cache directories,
detects virtualenv directories without descending into them (they get flagged
by the secrets scanner instead of ingested), and classifies files as text or
binary so downstream stages only ever read text.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import pathspec

_ALWAYS_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".ruff_cache"}
# Bulk dependency dirs: skipped for ingestion but recorded, never silent.
_DEPENDENCY_DIRS = {"node_modules"}
_VENV_DIR_NAMES = {".venv", "venv"}

#: Per-file content read cap — protects against pathological giant files.
MAX_CONTENT_BYTES = 2_000_000


@dataclass(frozen=True)
class ScannedFile:
    rel_path: str  # posix-style, relative to the scan root
    size_bytes: int
    is_text: bool


@dataclass
class ScanResult:
    root: Path
    files: list[ScannedFile] = field(default_factory=list)
    venv_dirs: list[str] = field(default_factory=list)
    skipped_dirs: list[str] = field(default_factory=list)  # e.g. node_modules
    ignored_count: int = 0  # files/dirs excluded by .gitignore

    @property
    def text_files(self) -> list[ScannedFile]:
        return [f for f in self.files if f.is_text]

    def render_tree(self, max_entries: int = 200) -> str:
        """ASCII tree of scanned files (ASCII so Windows consoles render it)."""
        lines = [f"{self.root.name}/"]
        shown = 0
        current_dir = None
        for file in self.files:
            if shown >= max_entries:
                lines.append(f"  ... and {len(self.files) - shown} more files")
                break
            parent = file.rel_path.rsplit("/", 1)[0] if "/" in file.rel_path else ""
            if parent and parent != current_dir:
                lines.append(f"  {parent}/")
            current_dir = parent or current_dir
            name = file.rel_path.rsplit("/", 1)[-1]
            indent = "    " if parent else "  "
            suffix = "" if file.is_text else "  [binary]"
            lines.append(f"{indent}{name}{suffix}")
            shown += 1
        return "\n".join(lines)


def _looks_like_text(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            chunk = handle.read(8192)
    except OSError:
        return False
    return b"\x00" not in chunk


def _is_venv_dir(path: Path, name: str) -> bool:
    return name in _VENV_DIR_NAMES or (path / "pyvenv.cfg").is_file()


def scan(root: Path) -> ScanResult:
    """Walk ``root`` and return the structural scan."""
    root = Path(root).resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"Not a folder: {root}")

    gitignore = root / ".gitignore"
    lines = (
        gitignore.read_text(encoding="utf-8", errors="replace").splitlines()
        if gitignore.is_file()
        else []
    )
    spec = pathspec.GitIgnoreSpec.from_lines(lines)

    result = ScanResult(root=root)
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()

        kept: list[str] = []
        for name in sorted(dirnames):
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            full = Path(dirpath) / name
            if name in _ALWAYS_SKIP_DIRS:
                continue
            # .gitignore first: a properly ignored venv/.env is the CORRECT
            # setup and must not be flagged — only content git would pick up
            # counts as committed-by-mistake.
            if spec.match_file(rel + "/"):  # dir patterns need a trailing slash
                result.ignored_count += 1
                continue
            if name in _DEPENDENCY_DIRS:
                result.skipped_dirs.append(rel)
                continue
            if _is_venv_dir(full, name):
                result.venv_dirs.append(rel)
                continue
            kept.append(name)
        dirnames[:] = kept

        for name in sorted(filenames):
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            if spec.match_file(rel):
                result.ignored_count += 1
                continue
            full = Path(dirpath) / name
            try:
                size = full.stat().st_size
            except OSError:
                continue
            result.files.append(
                ScannedFile(
                    rel_path=rel, size_bytes=size, is_text=_looks_like_text(full)
                )
            )
    return result


def read_text(root: Path, rel_path: str, max_bytes: int = MAX_CONTENT_BYTES) -> str:
    """Read a scanned file's text content, capped at ``max_bytes``."""
    with open(Path(root) / rel_path, "rb") as handle:
        data = handle.read(max_bytes)
    return data.decode("utf-8", errors="replace")
