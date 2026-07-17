"""Okapi BM25 lexical index — built from scratch, zero dependencies.

Dense embeddings blur exact identifiers: "pgvector", "Alembic",
"docker-compose" are lexical signals that resume claims are full of and
that cosine similarity treats as fuzz. BM25 nails them. This index is the
sparse half of hybrid retrieval (Phase 22A): both retrievers run, their
rankings merge via reciprocal rank fusion, and every surfaced candidate
still has to pass the verifier's semantic distance threshold — BM25 adds
recall, never credulity.

The implementation is textbook Okapi BM25 (k1=1.5, b=0.75) over a
code-aware tokenizer that splits snake_case and camelCase identifiers into
sub-tokens while keeping the original, so "KnowledgeBase" matches
"knowledge base" and "kb_dir_for_url" matches "url".
"""

from __future__ import annotations

import math
import re
from collections import Counter

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")

_K1 = 1.5
_B = 0.75

#: Reciprocal-rank-fusion constant — the standard 60 from the RRF paper.
RRF_K = 60


def tokenize(text: str) -> list[str]:
    """Code-aware tokens: whole identifiers plus their snake/camel parts."""
    out: list[str] = []
    for raw in _TOKEN_RE.findall(text):
        low = raw.lower()
        out.append(low)
        if "_" in raw:
            out.extend(p for p in low.split("_") if len(p) > 1)
        parts = _CAMEL_RE.findall(raw)
        if len(parts) > 1:
            out.extend(p.lower() for p in parts if len(p) > 1)
    return out


class BM25Index:
    """In-memory BM25 over ``{doc_id: text}``.

    Built lazily from the Chroma collection's own documents, so it can
    never drift out of sync with the vector store — there is no second
    index on disk to corrupt or forget to update.
    """

    def __init__(self, docs: dict[str, str]) -> None:
        self._tf: dict[str, Counter[str]] = {}
        self._doc_len: dict[str, int] = {}
        df: Counter[str] = Counter()

        for doc_id, text in docs.items():
            tokens = tokenize(text)
            counts = Counter(tokens)
            self._tf[doc_id] = counts
            self._doc_len[doc_id] = len(tokens)
            df.update(counts.keys())

        n_docs = max(len(docs), 1)
        self._avgdl = sum(self._doc_len.values()) / n_docs if self._doc_len else 1.0
        self._idf = {
            term: math.log((n_docs - freq + 0.5) / (freq + 0.5) + 1.0)
            for term, freq in df.items()
        }

    def __len__(self) -> int:
        return len(self._tf)

    def search(self, query: str, n: int = 10) -> list[tuple[str, float]]:
        """Top ``n`` (doc_id, score) for the query, best first."""
        q_terms = [t for t in tokenize(query) if t in self._idf]
        if not q_terms:
            return []

        scores: dict[str, float] = {}
        for doc_id, tf in self._tf.items():
            dl = self._doc_len[doc_id] or 1
            score = 0.0
            for term in q_terms:
                f = tf.get(term, 0)
                if not f:
                    continue
                idf = self._idf[term]
                score += (
                    idf * (f * (_K1 + 1)) / (f + _K1 * (1 - _B + _B * dl / self._avgdl))
                )
            if score > 0:
                scores[doc_id] = score

        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        return ranked[:n]


def rrf_fuse(rankings: list[list[str]], *, k: int = RRF_K) -> list[str]:
    """Reciprocal rank fusion: merge rankings into one, best first.

    score(d) = Σ over rankings 1/(k + rank_of_d). Documents high in ANY
    ranking surface; documents high in SEVERAL rankings surface first.
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)
    return [d for d, _ in sorted(scores.items(), key=lambda kv: -kv[1])]
