"""Compile a .tex file to PDF if a TeX toolchain is available."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CompileResult:
    success: bool
    pdf_path: Path | None
    tool_used: str | None
    error: str | None


def find_tex_compiler() -> str | None:
    """Return the name of an available TeX compiler, or None.

    ``tectonic`` is included because it's the easiest single-binary install
    for users without a full TeX distribution (https://tectonic-typesetting.github.io).
    """
    for cmd in ("latexmk", "tectonic", "pdflatex", "xelatex", "lualatex"):
        if shutil.which(cmd) is not None:
            return cmd
    return None


def compile_tex(tex_path: Path, *, compiler: str | None = None) -> CompileResult:
    """Compile a .tex file to PDF.

    Tries latexmk first, then pdflatex directly. Returns a result
    with the PDF path on success, or an error message on failure.
    """
    if compiler is None:
        compiler = find_tex_compiler()

    if compiler is None:
        return CompileResult(
            success=False,
            pdf_path=None,
            tool_used=None,
            error=(
                "No TeX compiler found. Install texlive/miktex,"
                " or compile manually with Overleaf."
            ),
        )

    tex_dir = tex_path.parent

    if compiler == "latexmk":
        cmd = [
            "latexmk",
            "-pdf",
            "-interaction=nonstopmode",
            "-output-directory=" + str(tex_dir),
            str(tex_path),
        ]
    elif compiler == "tectonic":
        # tectonic has its own CLI — no -interaction flag.
        cmd = ["tectonic", "--outdir", str(tex_dir), str(tex_path)]
    else:
        cmd = [
            compiler,
            "-interaction=nonstopmode",
            f"-output-directory={tex_dir}",
            str(tex_path),
        ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
            cwd=tex_dir,
        )
    except FileNotFoundError:
        return CompileResult(
            success=False,
            pdf_path=None,
            tool_used=compiler,
            error=f"{compiler} not found in PATH.",
        )
    except subprocess.TimeoutExpired:
        return CompileResult(
            success=False,
            pdf_path=None,
            tool_used=compiler,
            error=f"{compiler} timed out after 60 seconds.",
        )

    pdf_path = tex_path.with_suffix(".pdf")

    if pdf_path.exists():
        return CompileResult(
            success=True,
            pdf_path=pdf_path,
            tool_used=compiler,
            error=None,
        )

    stderr_tail = (result.stderr or "")[-500:]
    stdout_tail = (result.stdout or "")[-500:]
    error_text = (
        stderr_tail or stdout_tail or f"{compiler} exited with code {result.returncode}"
    )

    return CompileResult(
        success=False,
        pdf_path=None,
        tool_used=compiler,
        error=error_text,
    )
