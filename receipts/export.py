"""Export documents to PDF — markdown via pure Python, TeX via a compiler.

Markdown (dossiers, reports) converts with zero external programs:
``markdown`` renders HTML, ``xhtml2pdf`` renders the PDF. Both are plain
pip installs (the ``[pdf]`` extra). TeX genuinely requires a TeX engine —
we detect latexmk/tectonic/pdflatex and say exactly what to install when
none exists (or point at Overleaf).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from receipts.errors import ReceiptsError

_PDF_EXTRA_HELP = """\
PDF export for markdown needs the optional [pdf] extra:
  pip install codebase-receipts-cli[pdf]
(installs 'markdown' and 'xhtml2pdf' — pure Python, no system packages)"""

_STYLE = """
@page { size: a4; margin: 1.6cm; }
body { font-family: Helvetica, Arial, sans-serif; font-size: 10pt; color: #1a1a1a; }
h1 { font-size: 17pt; border-bottom: 2px solid #333; padding-bottom: 4px; }
h2 { font-size: 13pt; margin-top: 14pt; border-bottom: 1px solid #999; }
h3 { font-size: 11pt; margin-top: 10pt; }
code { font-family: Courier, monospace; font-size: 9pt; background: #f2f2f2; }
pre { background: #f2f2f2; padding: 6px; font-size: 8.5pt; }
blockquote { border-left: 3px solid #888; margin-left: 0;
             padding-left: 10px; color: #333; }
table { border-collapse: collapse; }
th, td { border: 1px solid #999; padding: 4px 8px; font-size: 9pt; }
hr { border: 0; border-top: 1px solid #bbb; }
"""


@dataclass(frozen=True)
class ExportResult:
    success: bool
    pdf_path: Path | None
    tool_used: str
    error: str | None = None


def export_markdown_pdf(md_path: Path, output: Path | None = None) -> ExportResult:
    """Render a markdown file to PDF with pure-Python tooling."""
    try:
        import markdown
        from xhtml2pdf import pisa
    except ImportError as exc:
        raise ReceiptsError(_PDF_EXTRA_HELP) from exc

    if output is None:
        output = md_path.with_suffix(".pdf")

    text = md_path.read_text(encoding="utf-8")
    body = markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists"])
    html = (
        "<html><head><style>"
        + _STYLE
        + "</style></head><body>"
        + body
        + "</body></html>"
    )

    with open(output, "wb") as fh:
        status = pisa.CreatePDF(src=html, dest=fh, encoding="utf-8")

    if status.err:
        return ExportResult(
            success=False,
            pdf_path=None,
            tool_used="xhtml2pdf",
            error=f"PDF rendering reported {status.err} error(s).",
        )
    return ExportResult(success=True, pdf_path=output, tool_used="xhtml2pdf")


def export_tex_pdf(tex_path: Path, output: Path | None = None) -> ExportResult:
    """Compile a .tex file to PDF via whatever TeX engine is installed."""
    from receipts.rewrite.compiler import compile_tex

    result = compile_tex(tex_path)
    if not result.success:
        error = result.error or "compilation failed"
        if result.tool_used is None:
            error += (
                "\n  Easiest single-binary install: tectonic"
                " (https://tectonic-typesetting.github.io) — or paste the"
                " .tex into Overleaf."
            )
        return ExportResult(
            success=False,
            pdf_path=None,
            tool_used=result.tool_used or "none",
            error=error,
        )

    pdf_path = result.pdf_path
    if output is not None and pdf_path is not None and output != pdf_path:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(pdf_path.read_bytes())
        pdf_path = output

    return ExportResult(
        success=True, pdf_path=pdf_path, tool_used=result.tool_used or "tex"
    )


def export_to_pdf(source: Path, output: Path | None = None) -> ExportResult:
    """Dispatch on extension: .md → xhtml2pdf, .tex → TeX compiler."""
    suffix = source.suffix.lower()
    if suffix in (".md", ".markdown"):
        return export_markdown_pdf(source, output)
    if suffix == ".tex":
        return export_tex_pdf(source, output)
    raise ReceiptsError(
        f"Don't know how to export '{source.suffix}' to PDF —" " supported: .md, .tex"
    )
