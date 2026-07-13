"""Tolerant JSON parsing for LLM responses.

Small models (and rate-limited lite tiers) frequently wrap valid JSON in
markdown fences, prepend prose, or use slightly-off shapes. This module
recovers the JSON when it's genuinely there — and raises when it isn't.
It never invents content: if nothing parseable exists, the caller keeps
its honest fallback (e.g. "plausible — response could not be parsed").
"""

from __future__ import annotations

import json
import re

_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def parse_json_loose(text: str):
    """``json.loads`` with markdown fences and surrounding prose stripped.

    Raises ``ValueError`` (or ``json.JSONDecodeError``) when no JSON value
    can be recovered.
    """
    if not text or not text.strip():
        raise ValueError("empty response")

    t = text.strip()

    fenced = _FENCE_RE.match(t)
    if fenced:
        t = fenced.group(1).strip()

    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass

    # Fall back to the outermost {...} or [...] block inside the text.
    starts = [i for i in (t.find("{"), t.find("[")) if i != -1]
    if not starts:
        raise ValueError("no JSON object or array found")
    start = min(starts)
    end = max(t.rfind("}"), t.rfind("]"))
    if end <= start:
        raise ValueError("no JSON object or array found")
    return json.loads(t[start : end + 1])
