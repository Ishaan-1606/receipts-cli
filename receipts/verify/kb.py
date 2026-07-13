"""Chroma-backed knowledge base over ingested code artifacts.

Artifacts from the extractor are already individual functions, classes, or
file excerpts — each one becomes a single Chroma document. Embeddings come
from whatever LLM provider the user configured (Ollama, Gemini, etc.),
keeping the KB module provider-agnostic.

Persistence lives under ``~/.receipts/kb/<project>/`` so scanned repos are
never polluted with index files.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import chromadb

from receipts.ingest.artifact_extractor import Artifact
from receipts.llm.provider import LLMProvider

_EMBED_BATCH_SIZE = 32


@dataclass(frozen=True)
class SearchResult:
    artifact_id: str
    rel_path: str
    kind: str
    name: str
    language: str
    start_line: int
    end_line: int
    code: str
    distance: float


class KnowledgeBase:
    """Vector store over code artifacts backed by ChromaDB."""

    def __init__(self, persist_dir: Path, collection_name: str = "artifacts"):
        self._persist_dir = Path(persist_dir)
        self._collection_name = collection_name
        self._client = chromadb.PersistentClient(path=str(self._persist_dir))
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def add_artifacts(
        self,
        artifacts: list[Artifact],
        provider: LLMProvider,
        *,
        batch_size: int = _EMBED_BATCH_SIZE,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> int:
        """Embed and store artifacts. Returns the number stored.

        ``on_progress(stored_so_far, total)`` fires after each batch so
        callers can show progress during slow (rate-limited) embedding runs.
        """
        if not artifacts:
            return 0

        stored = 0
        for start in range(0, len(artifacts), batch_size):
            batch = artifacts[start : start + batch_size]
            texts = [a.code for a in batch]
            embeddings = provider.embed(texts)
            ids = [_artifact_id(a) for a in batch]
            metadatas = [_artifact_meta(a) for a in batch]
            self._collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=texts,
                metadatas=metadatas,
            )
            stored += len(batch)
            if on_progress is not None:
                on_progress(stored, len(artifacts))
        return stored

    def search(
        self,
        query: str,
        provider: LLMProvider,
        n_results: int = 5,
    ) -> list[SearchResult]:
        """Embed a query and return the closest artifacts."""
        if self._collection.count() == 0:
            return []

        n_results = min(n_results, self._collection.count())
        embedding = provider.embed([query])[0]
        raw = self._collection.query(
            query_embeddings=[embedding],
            n_results=n_results,
            include=["documents", "metadatas", "distances"],
        )
        results: list[SearchResult] = []
        for i in range(len(raw["ids"][0])):
            meta = raw["metadatas"][0][i]
            results.append(
                SearchResult(
                    artifact_id=raw["ids"][0][i],
                    rel_path=meta.get("rel_path", ""),
                    kind=meta.get("kind", ""),
                    name=meta.get("name", ""),
                    language=meta.get("language", ""),
                    start_line=int(meta.get("start_line", 0)),
                    end_line=int(meta.get("end_line", 0)),
                    code=raw["documents"][0][i],
                    distance=raw["distances"][0][i],
                )
            )
        return results

    def count(self) -> int:
        return self._collection.count()

    def clear(self) -> None:
        """Drop all stored artifacts and recreate the collection."""
        self._client.delete_collection(self._collection_name)
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": "cosine"},
        )


def default_kb_dir(project_root: Path) -> Path:
    """Derive a per-project KB directory under ``~/.receipts/kb/``."""
    resolved = str(project_root.resolve())
    short_hash = hashlib.sha256(resolved.encode()).hexdigest()[:8]
    name = project_root.resolve().name
    return Path.home() / ".receipts" / "kb" / f"{name}_{short_hash}"


def _artifact_id(artifact: Artifact) -> str:
    key = f"{artifact.rel_path}:{artifact.kind}:{artifact.name}:{artifact.start_line}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _artifact_meta(artifact: Artifact) -> dict[str, str | int]:
    return {
        "rel_path": artifact.rel_path,
        "kind": artifact.kind,
        "name": artifact.name,
        "language": artifact.language,
        "start_line": artifact.start_line,
        "end_line": artifact.end_line,
    }
