"""Query-side intelligence (Phase 22D) — search the way code is written.

Resume claims are phrased for recruiters ("reduced query latency by 40%");
code is phrased for machines ("CREATE INDEX", "cache.get", "asyncio.gather").
Two techniques bridge the gap, both using the configured provider, both
metered, both OFF by default (``RECEIPTS_QUERY_EXPANSION=1`` to enable):

- **Multi-query expansion**: rewrite the claim into 2-3 short queries
  phrased the way the proving code would look.
- **HyDE** (hypothetical document embeddings): generate a small snippet of
  code that WOULD prove the claim, and search with that — a fake document
  finds real documents better than an abstract claim does.

Plus the ONE bounded reformulate-and-retry hop (Phase 22E's retry half):
if the first retrieval finds nothing above threshold, reformulate once and
try again. Once. Never an unbounded agent loop.
"""

from __future__ import annotations

import json
import os

from receipts.llm.json_utils import parse_json_loose
from receipts.llm.provider import LLMProvider

_EXPAND_SYSTEM = """\
You turn resume claims into code-search queries. Given a claim, write 2-3
SHORT queries (3-8 words each) phrased the way the implementing code would
look — function names, library names, config keys, SQL keywords.

Respond in JSON: {"queries": ["q1", "q2", "q3"]}
"""

_HYDE_SYSTEM = """\
You write hypothetical evidence. Given a resume claim, write a SHORT code
snippet (max 12 lines, any language that fits) that WOULD exist in a
codebase where the claim is true. Realistic identifiers, no comments
explaining yourself.

Respond in JSON: {"code": "the snippet"}
"""

_REFORMULATE_SYSTEM = """\
A code search for the claim below found nothing relevant. Write ONE
alternative search query (3-10 words) using different, more concrete
vocabulary — library names, patterns, or synonyms the code might use.

Respond in JSON: {"query": "the query"}
"""


def expansion_enabled() -> bool:
    """22D toggle — off unless RECEIPTS_QUERY_EXPANSION=1."""
    return os.environ.get("RECEIPTS_QUERY_EXPANSION", "0").strip() == "1"


def expand_queries(claim_text: str, provider: LLMProvider) -> list[str]:
    """2-3 code-phrased search queries for the claim (may be empty)."""
    try:
        completion = provider.complete(_EXPAND_SYSTEM, claim_text, json_mode=True)
        parsed = parse_json_loose(completion.text)
        raw = parsed.get("queries", [])
        if isinstance(raw, list):
            return [str(q).strip() for q in raw if str(q).strip()][:3]
    except (ValueError, json.JSONDecodeError, AttributeError, Exception):
        pass
    return []


def hyde_snippet(claim_text: str, provider: LLMProvider) -> str:
    """A hypothetical code snippet that would prove the claim ('' on failure)."""
    try:
        completion = provider.complete(_HYDE_SYSTEM, claim_text, json_mode=True)
        parsed = parse_json_loose(completion.text)
        return str(parsed.get("code", "")).strip()[:1200]
    except (ValueError, json.JSONDecodeError, AttributeError, Exception):
        return ""


def reformulate(claim_text: str, provider: LLMProvider) -> str:
    """One alternative query for the single bounded retry hop ('' on failure)."""
    try:
        completion = provider.complete(_REFORMULATE_SYSTEM, claim_text, json_mode=True)
        parsed = parse_json_loose(completion.text)
        return str(parsed.get("query", "")).strip()[:200]
    except (ValueError, json.JSONDecodeError, AttributeError, Exception):
        return ""
