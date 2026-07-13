"""Interactive slash-command REPL — chat-style UX for Receipts.

A lightweight REPL using stdlib input() + typer echo for colors.
Supports /ingest, /verify, /ama, /rewrite, /score, /status, /help, /quit.
Fuzzy-matches mistyped commands and suggests the closest match.
"""

from __future__ import annotations

import difflib
from pathlib import Path

import typer

from receipts.errors import ReceiptsError

# ---------------------------------------------------------------------------
# Command registry
# ---------------------------------------------------------------------------

_COMMANDS: dict[str, Command] = {}


class Command:
    def __init__(self, name: str, aliases: list[str], help_text: str, handler):
        self.name = name
        self.aliases = aliases
        self.help_text = help_text
        self.handler = handler

    @property
    def all_names(self) -> list[str]:
        return [self.name] + self.aliases


def _register(name: str, aliases: list[str], help_text: str):
    def decorator(fn):
        cmd = Command(name, aliases, help_text, fn)
        _COMMANDS[name] = cmd
        for alias in aliases:
            _COMMANDS[alias] = cmd
        return fn

    return decorator


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _echo(msg: str, color: str | None = None, bold: bool = False) -> None:
    typer.secho(msg, fg=color, bold=bold)


def _prompt(msg: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        val = input(f"  {msg}{suffix}: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return default
    return val or default


def _prompt_path(msg: str, must_exist: bool = True) -> Path | None:
    raw = _prompt(msg)
    if not raw:
        _echo("  (skipped)", color=typer.colors.YELLOW)
        return None
    p = Path(raw)
    if must_exist and not p.exists():
        _echo(f"  Not found: {p}", color=typer.colors.RED)
        return None
    return p


def _prompt_int(msg: str, default: int = 5) -> int:
    raw = _prompt(msg, str(default))
    try:
        return int(raw)
    except ValueError:
        return default


def _prompt_sections() -> list[str] | None:
    raw = _prompt("Sections to filter (comma-separated, or Enter for all)")
    if not raw:
        return None
    return [s.strip() for s in raw.split(",") if s.strip()]


def _check_provider_ready() -> bool:
    """Quick check if the configured provider is reachable."""
    try:
        from receipts.config import load_settings
        from receipts.llm.factory import get_provider

        settings = load_settings()
        get_provider(settings, verify=True)
        return True
    except Exception as exc:
        _echo(f"  Provider not ready: {exc}", color=typer.colors.RED)
        _echo(
            "  Check your .env config and that your provider is running.",
            color=typer.colors.YELLOW,
        )
        return False


# ---------------------------------------------------------------------------
# /help
# ---------------------------------------------------------------------------


@_register("help", ["h", "?"], "Show available commands")
def _cmd_help(args: str) -> None:
    _echo("")
    _echo("  Available commands:", bold=True)
    _echo("")

    seen: set[str] = set()
    for cmd in _COMMANDS.values():
        if cmd.name in seen:
            continue
        seen.add(cmd.name)
        aliases_str = f" ({', '.join(cmd.aliases)})" if cmd.aliases else ""
        _echo(f"    /{cmd.name:<10}{aliases_str}")
        _echo(f"      {cmd.help_text}")
    _echo("")
    _echo("  Type a command, or just start typing — I'll suggest the right one.")
    _echo("")


# ---------------------------------------------------------------------------
# /status
# ---------------------------------------------------------------------------


@_register("status", ["s", "info"], "Show provider, KB stats, and token spend")
def _cmd_status(args: str) -> None:
    from receipts.config import load_settings
    from receipts.ledger.token_ledger import TokenLedger

    _echo("")
    _echo("  Status", bold=True)
    _echo("")

    settings = load_settings()
    _echo(f"  Provider:  {settings.provider}")
    model_attr = {
        "ollama": "ollama_chat_model",
        "gemini": "gemini_chat_model",
        "anthropic": "anthropic_chat_model",
        "openai": "openai_chat_model",
    }.get(settings.provider)
    model = getattr(settings, model_attr, None) if model_attr else None
    _echo(f"  Model:     {model or '(default)'}")

    ready = _check_provider_ready()
    if ready:
        _echo("  Connected: Yes", color=typer.colors.GREEN)
    else:
        _echo("  Connected: No", color=typer.colors.RED)

    tl = TokenLedger()
    try:
        lt = tl.lifetime_summary()
    finally:
        tl.close()

    if lt.call_count > 0:
        _echo("")
        _echo(f"  LLM calls:     {lt.call_count}")
        _echo(f"  Input tokens:  {lt.total_input:,}")
        _echo(f"  Output tokens: {lt.total_output:,}")
        _echo(f"  Est. cost:     ${lt.total_cost:.4f}")
    else:
        _echo("  No LLM calls recorded yet.")
    _echo("")


# ---------------------------------------------------------------------------
# /ingest
# ---------------------------------------------------------------------------


@_register("ingest", ["i", "index"], "Ingest a codebase into the knowledge base")
def _cmd_ingest(args: str) -> None:
    _echo("")
    _echo("  Ingest a codebase", bold=True)
    _echo("")

    if args:
        source_path = Path(args)
    else:
        source_path = _prompt_path(
            "Path to codebase (folder or git URL)", must_exist=False
        )
        if source_path is None:
            return

    token_budget = _prompt_int("Token budget", default=100_000)

    if not _check_provider_ready():
        return

    _echo("")
    _echo(f"  Ingesting: {source_path}")
    _echo(f"  Budget:    {token_budget:,} tokens")
    _echo("")

    from receipts.cli import _run_ingest
    from receipts.ingest.git_source import cloned_repo, looks_like_git_url

    source_str = str(source_path)
    try:
        if looks_like_git_url(source_str):
            _echo("  Cloning...")
            with cloned_repo(source_str) as root:
                _run_ingest(root, token_budget)
        else:
            if not source_path.is_dir():
                _echo(f"  Not a folder: {source_path}", color=typer.colors.RED)
                return
            _run_ingest(source_path, token_budget)
    except (ReceiptsError, SystemExit) as exc:
        _echo(f"  Error: {exc}", color=typer.colors.RED)


# ---------------------------------------------------------------------------
# /verify
# ---------------------------------------------------------------------------


@_register("verify", ["v", "check-resume"], "Verify resume claims against the KB")
def _cmd_verify(args: str) -> None:
    _echo("")
    _echo("  Verify resume claims", bold=True)
    _echo("")

    resume_path = _prompt_path("Resume .tex path")
    if resume_path is None:
        return

    source_path = _prompt_path("Codebase folder (already ingested)")
    if source_path is None:
        return

    sections = _prompt_sections()
    threshold = 0.5

    do_rewrite = _prompt("Include rewrites? (y/n)", "n").lower().startswith("y")
    jd_raw = _prompt("Job description file path (or Enter to skip)")
    jd_path = jd_raw if jd_raw else None

    if not _check_provider_ready():
        return

    _echo("")
    from receipts.cli import _run_verify

    try:
        _run_verify(resume_path, source_path, do_rewrite, jd_path, threshold, sections)
    except (ReceiptsError, SystemExit) as exc:
        _echo(f"  Error: {exc}", color=typer.colors.RED)


# ---------------------------------------------------------------------------
# /ama
# ---------------------------------------------------------------------------


@_register("ama", ["a", "interview", "mock"], "Start a mock interview session")
def _cmd_ama(args: str) -> None:
    _echo("")
    _echo("  Mock Interview (AMA)", bold=True)
    _echo("")

    resume_path = _prompt_path("Resume .tex path")
    if resume_path is None:
        return

    source_path = _prompt_path("Codebase folder (already ingested)")
    if source_path is None:
        return

    rounds = _prompt_int("Number of rounds", default=5)
    sections = _prompt_sections()

    use_tui = _prompt("Use TUI chat interface? (y/n)", "y").lower().startswith("y")

    if not _check_provider_ready():
        return

    _echo("")
    if use_tui:
        from receipts.tui.ama_app import AmaApp

        ama_app = AmaApp(
            resume_path,
            source_path,
            n_rounds=rounds,
            threshold=0.5,
            sections=sections,
        )
        ama_app.run()
    else:
        from receipts.cli import _run_ama

        try:
            _run_ama(resume_path, source_path, rounds, 0.5, sections)
        except (ReceiptsError, SystemExit) as exc:
            _echo(f"  Error: {exc}", color=typer.colors.RED)


# ---------------------------------------------------------------------------
# /rewrite
# ---------------------------------------------------------------------------


@_register(
    "rewrite",
    ["r", "rw", "optimize"],
    "Rewrite weak bullets and generate optimized .tex",
)
def _cmd_rewrite(args: str) -> None:
    _echo("")
    _echo("  ATS-Optimized Rewrite", bold=True)
    _echo("")

    resume_path = _prompt_path("Resume .tex path")
    if resume_path is None:
        return

    source_path = _prompt_path("Codebase folder (already ingested)")
    if source_path is None:
        return

    sections = _prompt_sections()
    output_raw = _prompt("Output .tex path (or Enter for default)")
    output_path = output_raw if output_raw else None

    jd_raw = _prompt("Job description file (or Enter to skip)")
    jd_path = jd_raw if jd_raw else None

    compile_pdf = _prompt("Compile to PDF? (y/n)", "n").lower().startswith("y")

    if not _check_provider_ready():
        return

    _echo("")
    from receipts.cli import _run_rewrite_pipeline

    try:
        _run_rewrite_pipeline(
            resume_path,
            source_path,
            output_path,
            0.5,
            sections,
            compile_pdf,
            jd_path,
        )
    except (ReceiptsError, SystemExit) as exc:
        _echo(f"  Error: {exc}", color=typer.colors.RED)


# ---------------------------------------------------------------------------
# /score
# ---------------------------------------------------------------------------


@_register("score", ["sc", "ats"], "Score resume against a JD (ATS scoring engine)")
def _cmd_score(args: str) -> None:
    _echo("")
    _echo("  ATS Score", bold=True)
    _echo("")

    resume_path = _prompt_path("Resume .tex path")
    if resume_path is None:
        return

    jd_path = _prompt_path("Job description file path")
    if jd_path is None:
        return

    compare_raw = _prompt("Compare against another .tex? (path or Enter to skip)")
    compare_path = compare_raw if compare_raw else None

    show_stats = False
    if compare_path:
        show_stats = (
            _prompt("Show statistical analysis? (y/n)", "y").lower().startswith("y")
        )

    _echo("")
    from receipts.cli import _run_score

    try:
        _run_score(resume_path, jd_path, compare_path, show_stats)
    except (ReceiptsError, SystemExit) as exc:
        _echo(f"  Error: {exc}", color=typer.colors.RED)


# ---------------------------------------------------------------------------
# /dossier
# ---------------------------------------------------------------------------


@_register("dossier", ["d", "prep"], "Generate the interview defense dossier")
def _cmd_dossier(args: str) -> None:
    _echo("")
    _echo("  Interview Defense Dossier", bold=True)
    _echo("")

    resume_path = _prompt_path("Resume .tex path")
    if resume_path is None:
        return

    source_path = _prompt_path("Codebase folder (already ingested)")
    if source_path is None:
        return

    entries_raw = _prompt("Entry to cover (substring, or Enter for all)")
    entries = [entries_raw] if entries_raw else None

    output = _prompt("Output file", "dossier.md")

    if not _check_provider_ready():
        return

    _echo("")
    from receipts.cli import _run_dossier

    try:
        _run_dossier(resume_path, source_path, output, 0.5, None, entries)
    except (ReceiptsError, SystemExit) as exc:
        _echo(f"  Error: {exc}", color=typer.colors.RED)


# ---------------------------------------------------------------------------
# /readiness
# ---------------------------------------------------------------------------


@_register("readiness", ["rd", "progress"], "Show mock-interview readiness trends")
def _cmd_readiness(args: str) -> None:
    from receipts.cli import readiness as readiness_cmd

    _echo("")
    try:
        readiness_cmd()
    except (ReceiptsError, SystemExit) as exc:
        _echo(f"  Error: {exc}", color=typer.colors.RED)
    _echo("")


# ---------------------------------------------------------------------------
# /quit
# ---------------------------------------------------------------------------


@_register("quit", ["q", "exit", "bye"], "Exit the interactive session")
def _cmd_quit(args: str) -> None:
    _echo("")
    _echo("  Later. Go crush that interview.", color=typer.colors.GREEN)
    _echo("")
    raise SystemExit(0)


# ---------------------------------------------------------------------------
# Fuzzy matching
# ---------------------------------------------------------------------------


def _find_command(raw: str) -> tuple[Command | None, str]:
    """Match user input to a command. Returns (command, remaining_args)."""
    raw = raw.strip()
    if not raw:
        return None, ""

    if raw.startswith("/"):
        raw = raw[1:]

    parts = raw.split(None, 1)
    cmd_str = parts[0].lower()
    args = parts[1] if len(parts) > 1 else ""

    if cmd_str in _COMMANDS:
        return _COMMANDS[cmd_str], args

    matches = difflib.get_close_matches(
        cmd_str, list(_COMMANDS.keys()), n=1, cutoff=0.5
    )
    if matches:
        return _COMMANDS[matches[0]], args

    return None, raw


# ---------------------------------------------------------------------------
# Main REPL loop
# ---------------------------------------------------------------------------

_BANNER = """
  ┌─────────────────────────────────────────────┐
  │  RECEIPTS — Interactive Mode                │
  │                                             │
  │  Type /help for commands, /quit to exit.    │
  │  Just start typing — I'll figure it out.    │
  └─────────────────────────────────────────────┘
"""


def run_repl() -> None:
    """Start the interactive REPL session."""
    _echo(_BANNER, color=typer.colors.CYAN, bold=True)

    while True:
        try:
            raw = input("  receipts> ").strip()
        except (EOFError, KeyboardInterrupt):
            _echo("")
            _cmd_quit("")
            break

        if not raw:
            continue

        cmd, args = _find_command(raw)

        if cmd is None:
            matches = difflib.get_close_matches(
                raw.lstrip("/").split()[0].lower(),
                list(_COMMANDS.keys()),
                n=3,
                cutoff=0.4,
            )
            if matches:
                suggestions = ", ".join(f"/{m}" for m in matches)
                _echo(
                    f"  Unknown command. Did you mean: {suggestions}?",
                    color=typer.colors.YELLOW,
                )
            else:
                _echo(
                    f"  Unknown command: '{raw}'. Type /help for options.",
                    color=typer.colors.YELLOW,
                )
            continue

        try:
            cmd.handler(args)
        except SystemExit:
            break
        except Exception as exc:
            _echo(f"  Unexpected error: {exc}", color=typer.colors.RED)
