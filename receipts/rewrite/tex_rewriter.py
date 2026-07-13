"""Surgical TeX bullet replacement.

Copies the original .tex file verbatim and replaces only the bullet
points that have rewrites — everything else (formatting, macros,
headers, education, skills) is preserved exactly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from receipts.resume.tex_parser import clean_tex
from receipts.verify.rewriter import RewriteResult


@dataclass(frozen=True)
class TexRewriteReport:
    original_path: Path
    output_path: Path
    replacements: int
    skipped: int


def _normalize(text: str) -> str:
    """Collapse whitespace for fuzzy matching."""
    return re.sub(r"\s+", " ", text).strip().lower()


def _find_item_spans(tex: str) -> list[tuple[int, int, str]]:
    r"""Find all \item blocks in the TeX source.

    Returns (start, end, cleaned_text) for each \item.
    The span covers from ``\item`` to just before the next ``\item``,
    ``\end{highlights}``, or ``\end{``.
    """
    pattern = re.compile(r"\\item\s+", re.DOTALL)
    matches = list(pattern.finditer(tex))
    spans: list[tuple[int, int, str]] = []

    for i, m in enumerate(matches):
        start = m.start()
        if i + 1 < len(matches):
            end = matches[i + 1].start()
        else:
            end_hl = tex.find(r"\end{highlights}", m.end())
            end_env = tex.find(r"\end{", m.end())
            if end_hl != -1:
                end = end_hl
            elif end_env != -1:
                end = end_env
            else:
                end = len(tex)

        raw = tex[m.end() : end].strip()
        cleaned = clean_tex(raw)
        spans.append((start, end, cleaned))

    return spans


def _match_rewrite(
    cleaned_item: str, rewrites: list[RewriteResult]
) -> RewriteResult | None:
    """Find the rewrite whose original matches this item's cleaned text."""
    norm_item = _normalize(cleaned_item)
    for rw in rewrites:
        if rw.original == rw.rewritten:
            continue
        norm_orig = _normalize(rw.original)
        if norm_orig == norm_item:
            return rw
        if len(norm_orig) > 20 and norm_orig in norm_item:
            return rw
        if len(norm_item) > 20 and norm_item in norm_orig:
            return rw
    return None


def _plain_to_tex_bullet(text: str) -> str:
    """Convert a plain-text rewritten bullet into minimal LaTeX.

    Wraps technology names and numbers in \\textbf{} to match typical
    resume styling. Escapes LaTeX-special characters.
    """
    s = text
    s = s.replace("&", "\\&")
    s = s.replace("%", "\\%")
    s = s.replace("#", "\\#")
    s = s.replace("~", "\\textasciitilde{}")
    return s


def rewrite_tex(
    original_path: Path,
    rewrites: list[RewriteResult],
    output_path: Path | None = None,
    *,
    section_filter: str | None = None,
) -> TexRewriteReport:
    """Copy the .tex file and surgically replace rewritten bullets.

    Parameters
    ----------
    original_path:
        Path to the original .tex resume file.
    rewrites:
        List of RewriteResult from the verification pipeline.
    output_path:
        Where to write the modified .tex. Defaults to
        ``<original_stem>_optimized.tex`` next to the original.
    section_filter:
        If given, only replace bullets inside \\section{} blocks whose
        name contains this substring (case-insensitive). Useful for
        limiting changes to just the Projects section.
    """
    if output_path is None:
        output_path = original_path.with_stem(original_path.stem + "_optimized")

    tex = original_path.read_text(encoding="utf-8")
    actionable = [rw for rw in rewrites if rw.original != rw.rewritten]

    if not actionable:
        output_path.write_text(tex, encoding="utf-8")
        return TexRewriteReport(
            original_path=original_path,
            output_path=output_path,
            replacements=0,
            skipped=0,
        )

    if section_filter:
        section_ranges = _section_ranges(tex, section_filter)
    else:
        section_ranges = None

    replacements: list[tuple[int, int, str]] = []
    matched_rewrites: set[int] = set()

    def _in_section(pos: int) -> bool:
        if section_ranges is None:
            return True
        return any(s <= pos < e for s, e in section_ranges)

    def _overlaps_claimed(start: int, end: int) -> bool:
        return any(start < e and s < end for s, e, _ in replacements)

    # Pass 1 — replace by identity: the bullet's raw TeX (carried through
    # the claim → verification → rewrite pipeline) is a verbatim substring
    # of this file, so an exact find pinpoints it. This also covers bullets
    # that aren't \item lines at all (e.g. onecolentry skills rows).
    for rw in actionable:
        raw = getattr(rw, "original_raw", "")
        if not raw or len(raw.strip()) < 10:
            continue
        idx = tex.find(raw)
        if idx == -1 or tex.find(raw, idx + 1) != -1:
            continue  # absent or ambiguous — leave it to the fuzzy pass
        if not _in_section(idx) or _overlaps_claimed(idx, idx + len(raw)):
            continue
        matched_rewrites.add(id(rw))
        replacements.append((idx, idx + len(raw), _plain_to_tex_bullet(rw.rewritten)))

    # Pass 2 — legacy fuzzy match over \item spans for anything left
    # (externally supplied rewrites, or raw text that didn't resolve).
    spans = _find_item_spans(tex)
    remaining = [rw for rw in actionable if id(rw) not in matched_rewrites]

    for start, end, cleaned in spans:
        if not _in_section(start) or _overlaps_claimed(start, end):
            continue

        rw = _match_rewrite(cleaned, remaining)
        if rw is not None:
            rw_idx = id(rw)
            if rw_idx not in matched_rewrites:
                matched_rewrites.add(rw_idx)
                new_item = f"\\item {_plain_to_tex_bullet(rw.rewritten)}"
                ws_after = ""
                raw_after = tex[end - 1 : end]
                if raw_after == "\n":
                    ws_after = "\n"
                replacements.append((start, end, new_item + ws_after))

    result_tex = tex
    for start, end, replacement in sorted(replacements, reverse=True):
        result_tex = result_tex[:start] + replacement + result_tex[end:]

    output_path.write_text(result_tex, encoding="utf-8")

    return TexRewriteReport(
        original_path=original_path,
        output_path=output_path,
        replacements=len(replacements),
        skipped=len(actionable) - len(replacements),
    )


def _section_ranges(tex: str, filter_str: str) -> list[tuple[int, int]]:
    r"""Find byte ranges of \section{} blocks matching the filter."""
    section_re = re.compile(r"\\section\{", re.DOTALL)
    hits = list(section_re.finditer(tex))
    ranges: list[tuple[int, int]] = []

    lower_filter = filter_str.lower()

    for idx, m in enumerate(hits):
        brace_start = m.start() + len("\\section")
        depth = 0
        i = brace_start
        while i < len(tex):
            if tex[i] == "{":
                depth += 1
            elif tex[i] == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        section_name = clean_tex(tex[brace_start + 1 : i])

        if lower_filter in section_name.lower():
            sec_start = m.start()
            sec_end = hits[idx + 1].start() if idx + 1 < len(hits) else len(tex)
            ranges.append((sec_start, sec_end))

    return ranges
