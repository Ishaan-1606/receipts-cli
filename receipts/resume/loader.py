"""One entry point for loading a resume, whatever the format.

``.tex`` gets the macro-aware parser (exact structure, enables surgical
rewriting); ``.pdf`` and ``.txt`` get the layout-heuristic parser. Both
return the same ``ParsedResume``, so every downstream consumer is
format-agnostic. Rewriting the .tex file itself is the one flow that
genuinely requires the .tex source — its command guards for that.
"""

from __future__ import annotations

from pathlib import Path

from receipts.errors import ReceiptsError
from receipts.resume.tex_parser import ParsedResume


def load_resume(path: Path) -> ParsedResume:
    suffix = path.suffix.lower()
    if suffix == ".tex":
        from receipts.resume.tex_parser import parse_file

        return parse_file(path)
    if suffix == ".pdf":
        from receipts.resume.pdf_parser import parse_pdf

        return parse_pdf(path)
    if suffix in (".txt", ".md"):
        from receipts.resume.pdf_parser import parse_text

        return parse_text(path.read_text(encoding="utf-8", errors="replace"))
    raise ReceiptsError(
        f"Unsupported resume format '{suffix or path.name}'."
        " Use a .tex source, a text-based .pdf, or a plain .txt export."
    )
