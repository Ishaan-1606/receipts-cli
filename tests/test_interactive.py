"""Tests for receipts.interactive.repl — slash-command REPL."""

from __future__ import annotations

from receipts.interactive.repl import (
    _COMMANDS,
    _find_command,
)


def test_help_command_registered():
    assert "help" in _COMMANDS
    assert _COMMANDS["help"].name == "help"


def test_all_core_commands_registered():
    expected = {"help", "status", "ingest", "verify", "ama", "rewrite", "score", "quit"}
    registered = {cmd.name for cmd in _COMMANDS.values()}
    assert expected.issubset(registered)


def test_every_cli_command_has_a_slash_equivalent():
    """Phase 17: the palette covers every CLI subcommand (interactive itself
    excluded — you're already in it)."""
    expected = {
        "check",
        "setup",
        "ingest",
        "verify",
        "tui",
        "ama",
        "rewrite",
        "score",
        "dossier",
        "readiness",
        "export",
        "ledger",
        "dashboard",
    }
    registered = {cmd.name for cmd in _COMMANDS.values()}
    assert expected.issubset(registered)


def test_aliases_registered():
    assert "h" in _COMMANDS
    assert "s" in _COMMANDS
    assert "i" in _COMMANDS
    assert "v" in _COMMANDS
    assert "a" in _COMMANDS
    assert "r" in _COMMANDS
    assert "sc" in _COMMANDS
    assert "q" in _COMMANDS


def test_alias_points_to_same_command():
    assert _COMMANDS["h"].name == "help"
    assert _COMMANDS["i"].name == "ingest"
    assert _COMMANDS["q"].name == "quit"
    assert _COMMANDS["a"].name == "ama"
    assert _COMMANDS["sc"].name == "score"


def test_find_command_exact():
    cmd, args = _find_command("/help")
    assert cmd is not None
    assert cmd.name == "help"
    assert args == ""


def test_find_command_without_slash():
    cmd, args = _find_command("help")
    assert cmd is not None
    assert cmd.name == "help"


def test_find_command_with_args():
    cmd, args = _find_command("/ingest ./my-project")
    assert cmd is not None
    assert cmd.name == "ingest"
    assert args == "./my-project"


def test_find_command_alias():
    cmd, args = _find_command("i")
    assert cmd is not None
    assert cmd.name == "ingest"


def test_find_command_fuzzy_match():
    cmd, args = _find_command("hep")
    assert cmd is not None
    assert cmd.name == "help"


def test_find_command_fuzzy_ingest():
    cmd, args = _find_command("inges")
    assert cmd is not None
    assert cmd.name == "ingest"


def test_find_command_fuzzy_verify():
    cmd, args = _find_command("verfy")
    assert cmd is not None
    assert cmd.name == "verify"


def test_find_command_empty():
    cmd, args = _find_command("")
    assert cmd is None


def test_find_command_totally_unknown():
    cmd, args = _find_command("xyzabc123")
    assert cmd is None


def test_find_command_case_insensitive():
    cmd, args = _find_command("HELP")
    assert cmd is not None
    assert cmd.name == "help"


def test_find_command_mixed_case():
    cmd, args = _find_command("/Ingest")
    assert cmd is not None
    assert cmd.name == "ingest"


def test_command_all_names():
    cmd = _COMMANDS["help"]
    names = cmd.all_names
    assert "help" in names
    assert "h" in names
    assert "?" in names


def test_command_help_text_not_empty():
    for cmd in _COMMANDS.values():
        assert cmd.help_text, f"Command {cmd.name} has empty help text"


def test_each_command_has_handler():
    for cmd in _COMMANDS.values():
        assert callable(cmd.handler), f"Command {cmd.name} handler not callable"


def test_score_alias_ats():
    cmd, args = _find_command("ats")
    assert cmd is not None
    assert cmd.name == "score"


def test_rewrite_alias_optimize():
    cmd, args = _find_command("optimize")
    assert cmd is not None
    assert cmd.name == "rewrite"


def test_ama_alias_interview():
    cmd, args = _find_command("interview")
    assert cmd is not None
    assert cmd.name == "ama"


def test_ama_alias_mock():
    cmd, args = _find_command("mock")
    assert cmd is not None
    assert cmd.name == "ama"


def test_quit_alias_exit():
    cmd, args = _find_command("exit")
    assert cmd is not None
    assert cmd.name == "quit"


def test_quit_alias_bye():
    cmd, args = _find_command("bye")
    assert cmd is not None
    assert cmd.name == "quit"


def test_check_is_exact_not_fuzzy_verify():
    """/check must hit the connectivity check, not fuzzy-match check-resume."""
    cmd, args = _find_command("/check")
    assert cmd is not None
    assert cmd.name == "check"


def test_check_resume_alias_still_verify():
    cmd, args = _find_command("check-resume")
    assert cmd is not None
    assert cmd.name == "verify"


def test_tui_alias_t():
    cmd, args = _find_command("t")
    assert cmd is not None
    assert cmd.name == "tui"


def test_export_alias_pdf():
    cmd, args = _find_command("pdf")
    assert cmd is not None
    assert cmd.name == "export"


def test_export_with_inline_path_arg():
    cmd, args = _find_command("/export dossier.md")
    assert cmd is not None
    assert cmd.name == "export"
    assert args == "dossier.md"


def test_ledger_alias_tokens():
    cmd, args = _find_command("tokens")
    assert cmd is not None
    assert cmd.name == "ledger"


def test_dashboard_alias_dash():
    cmd, args = _find_command("dash")
    assert cmd is not None
    assert cmd.name == "dashboard"


def test_setup_alias_configure():
    cmd, args = _find_command("configure")
    assert cmd is not None
    assert cmd.name == "setup"
