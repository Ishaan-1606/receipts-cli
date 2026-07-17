"""Compile a .tex file to PDF if a TeX toolchain is available."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CompileResult:
    success: bool
    pdf_path: Path | None
    tool_used: str | None
    error: str | None


# Well-known per-platform binary locations that may not be on PATH yet
# (e.g. MiKTeX installs to AppData on Windows; MacTeX to /Library).
_EXTRA_SEARCH_PATHS: list[str] = []

if sys.platform == "win32":
    _local = os.environ.get("LOCALAPPDATA", "")
    _program_files = os.environ.get("ProgramFiles", "C:\\Program Files")
    _EXTRA_SEARCH_PATHS = [
        os.path.join(_local, "Programs", "MiKTeX", "miktex", "bin", "x64"),
        os.path.join(_program_files, "MiKTeX", "miktex", "bin", "x64"),
        os.path.join(_program_files, "MiKTeX 2.9", "miktex", "bin", "x64"),
    ]
elif sys.platform == "darwin":
    _EXTRA_SEARCH_PATHS = [
        "/Library/TeX/texbin",
        "/usr/local/texlive/2024/bin/universal-darwin",
        "/usr/local/texlive/2023/bin/universal-darwin",
    ]


def _which_extended(cmd: str) -> str | None:
    """Like shutil.which but also searches known TeX install locations."""
    found = shutil.which(cmd)
    if found:
        return found
    exe = cmd if sys.platform != "win32" else cmd + ".exe"
    for extra in _EXTRA_SEARCH_PATHS:
        candidate = os.path.join(extra, exe)
        if os.path.isfile(candidate):
            return candidate
    return None


def find_tex_compiler() -> str | None:
    """Return the NAME of the first available TeX compiler, or None.

    Preference order is platform-aware: on Windows latexmk needs Perl (rarely
    installed), so pdflatex leads; on Unix latexmk leads. Searches PATH plus
    known install locations (MiKTeX on Windows, MacTeX on macOS).
    """
    # On Windows latexmk requires Perl which is rarely installed; prefer
    # pdflatex directly and fall back to latexmk only on Unix where Perl ships.
    if sys.platform == "win32":
        order = ("pdflatex", "xelatex", "lualatex", "latexmk", "tectonic")
    else:
        order = ("latexmk", "pdflatex", "xelatex", "lualatex", "tectonic")
    for cmd in order:
        if _which_extended(cmd):
            return cmd
    return None


def compile_tex(tex_path: Path, *, compiler: str | None = None) -> CompileResult:
    """Compile a .tex file to PDF.

    Returns a CompileResult with the PDF path on success, or a descriptive
    error message on failure. Checks for the PDF by path (not exit code) so
    MiKTeX's non-zero-on-warning behaviour doesn't cause false negatives.
    """
    if compiler is None:
        compiler = find_tex_compiler()

    if compiler is None:
        return CompileResult(
            success=False,
            pdf_path=None,
            tool_used=None,
            error=(
                "No TeX compiler found. Install one of:\n"
                "  • MiKTeX (Windows): https://miktex.org/download\n"
                "  • MacTeX  (macOS):  https://www.tug.org/mactex/\n"
                "  • TeX Live (Linux): sudo apt install texlive-full\n"
                "  • tectonic (any):   https://tectonic-typesetting.github.io\n"
                "Or paste your .tex into https://overleaf.com to compile online."
            ),
        )

    # Resolve the compiler to a full path (may live off PATH, e.g. MiKTeX).
    compiler_path = _which_extended(compiler)
    if compiler_path is None:
        return CompileResult(
            success=False,
            pdf_path=None,
            tool_used=compiler,
            error=f"{compiler} not found in PATH.",
        )

    tex_dir = tex_path.parent

    if compiler == "latexmk":
        cmd = [
            compiler_path,
            "-pdf",
            "-interaction=nonstopmode",
            "-output-directory=" + str(tex_dir),
            str(tex_path),
        ]
    elif compiler == "tectonic":
        cmd = [compiler_path, "--outdir", str(tex_dir), str(tex_path)]
    else:
        # pdflatex / xelatex / lualatex
        cmd = [
            compiler_path,
            "-interaction=nonstopmode",
            f"-output-directory={tex_dir}",
            str(tex_path),
        ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            cwd=tex_dir,
        )
    except FileNotFoundError:
        return CompileResult(
            success=False,
            pdf_path=None,
            tool_used=compiler,
            error=f"{compiler} disappeared from PATH mid-run.",
        )
    except subprocess.TimeoutExpired:
        return CompileResult(
            success=False,
            pdf_path=None,
            tool_used=compiler,
            error=f"{compiler} timed out after 120 seconds.",
        )

    pdf_path = tex_path.with_suffix(".pdf")

    # Check the file — MiKTeX exits non-zero even on success (update nag).
    if pdf_path.exists():
        return CompileResult(
            success=True,
            pdf_path=pdf_path,
            tool_used=compiler,
            error=None,
        )

    # Pull the most useful tail of output for the error message.
    combined = (result.stderr or "") + (result.stdout or "")
    # Strip the MiKTeX update nag — it's not an error.
    lines = [
        ln
        for ln in combined.splitlines()
        if "check for MiKTeX updates" not in ln and "major issue" not in ln
    ]
    error_text = "\n".join(lines[-20:]) or (
        f"{compiler} exited with code {result.returncode}"
    )

    return CompileResult(
        success=False,
        pdf_path=None,
        tool_used=compiler,
        error=error_text,
    )
