"""Source manifest — which KB belongs to which ingested source.

A small JSON file (``~/.receipts/kb/manifest.json``) recording every source
that was ever ingested: local folders and remote URLs alike, each with the
KB directory it produced and a short alias. This is what lets every command
accept ``receipts verify resume.tex owner/repo`` (or the full URL, or a
folder name) anywhere a codebase folder is accepted — the KB outlives the
temp clone.

The manifest never stores credentials; remote entries hold the canonical
URL with any embedded tokens already stripped.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

_DEFAULT_MANIFEST_PATH = Path.home() / ".receipts" / "kb" / "manifest.json"


@dataclass(frozen=True)
class SourceEntry:
    source: str  # canonical URL or resolved local path
    kb_dir: str
    alias: str  # short label: "owner/repo" or the folder name
    kind: str  # "remote" | "local"
    last_ingested: float


def _load(manifest_path: Path) -> dict:
    if not manifest_path.is_file():
        return {"version": 1, "sources": {}}
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "sources": {}}
    if not isinstance(data.get("sources"), dict):
        data["sources"] = {}
    return data


def record_source(
    source: str,
    kb_dir: Path,
    *,
    alias: str,
    kind: str,
    manifest_path: Path | None = None,
) -> None:
    """Record (or refresh) a source → KB mapping after a successful ingest."""
    path = manifest_path or _DEFAULT_MANIFEST_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _load(path)
    data["sources"][source] = asdict(
        SourceEntry(
            source=source,
            kb_dir=str(kb_dir),
            alias=alias,
            kind=kind,
            last_ingested=time.time(),
        )
    )
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def lookup_source(
    spec: str,
    *,
    manifest_path: Path | None = None,
) -> SourceEntry | None:
    """Find a recorded source by exact source key or by alias (case-insensitive).

    Alias lookups prefer the most recently ingested entry when two sources
    share an alias — the newest ingest is almost always the one meant.
    """
    path = manifest_path or _DEFAULT_MANIFEST_PATH
    data = _load(path)
    sources = data["sources"]

    if spec in sources:
        return SourceEntry(**sources[spec])

    wanted = spec.strip().lower()
    matches = [
        SourceEntry(**e)
        for e in sources.values()
        if e.get("alias", "").lower() == wanted
    ]
    if not matches:
        return None
    # Ties matter: two ingests inside one clock tick (Windows' time.time()
    # granularity is ~15ms) share a timestamp, and max() would return the
    # FIRST match — the older record. Walk in manifest order with >= so the
    # later-written entry wins, which is what "most recently ingested" means.
    newest = matches[0]
    for entry in matches[1:]:
        if entry.last_ingested >= newest.last_ingested:
            newest = entry
    return newest


def known_aliases(*, manifest_path: Path | None = None) -> list[str]:
    """All recorded aliases, newest first — for friendly error messages."""
    path = manifest_path or _DEFAULT_MANIFEST_PATH
    data = _load(path)
    entries = sorted(
        data["sources"].values(),
        key=lambda e: -float(e.get("last_ingested", 0)),
    )
    seen: set[str] = set()
    out: list[str] = []
    for e in entries:
        alias = e.get("alias", "")
        if alias and alias not in seen:
            seen.add(alias)
            out.append(alias)
    return out
