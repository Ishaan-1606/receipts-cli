"""Secrets scanner — pure string-level tests, no filesystem, no network.

Every "secret" below is fabricated for testing; none is a real credential.
"""

from __future__ import annotations

from receipts.ingest.secrets_scanner import (
    SecretsReport,
    flag_special_paths,
    redact,
    scan_text,
)

FAKE_AWS_KEY = "AKIA" + "IOSFODNN7EXAMPLE"
FAKE_GOOGLE_KEY = "AIza" + "SyA" + "a" * 32
FAKE_SK_KEY = "sk-" + "abcdefghijklmnopqrstuvwxyz123456"
FAKE_PRIVATE_KEY_HEADER = "-----BEGIN " + "RSA PRIVATE KEY-----"


def kinds(findings) -> set[str]:
    return {f.kind for f in findings}


def test_detects_wellknown_key_formats() -> None:
    text = "\n".join(
        [
            f"aws = '{FAKE_AWS_KEY}'",
            f"google = '{FAKE_GOOGLE_KEY}'",
            f"llm = '{FAKE_SK_KEY}'",
            FAKE_PRIVATE_KEY_HEADER,
        ]
    )
    found = kinds(scan_text("config.py", text))
    assert "aws-access-key-id" in found
    assert "google-api-key" in found
    assert "sk-style-api-key" in found
    assert "private-key-block" in found


def test_detects_credential_assignments() -> None:
    findings = scan_text("settings.py", 'password = "hunter2hunter2"')
    assert "credential-assignment" in kinds(findings)
    assert findings[0].line == 1


def test_entropy_flags_random_but_not_plain_code() -> None:
    random_ish = "kJ8mNp2qRs5tUv9wXy3zAb6cDe1fGh4i"
    findings = scan_text("notes.txt", f"blob = {random_ish}")
    assert "high-entropy-string" in kinds(findings)

    boring = scan_text("mod.py", "def compute_total_price(items):\n    return 1\n")
    assert boring == []


def test_named_pattern_match_is_not_double_reported_as_entropy() -> None:
    findings = scan_text("k.py", f"x = '{FAKE_GOOGLE_KEY}'")
    assert "high-entropy-string" not in kinds(findings)


def test_env_file_flagged_but_env_example_is_fine() -> None:
    findings = flag_special_paths(
        ["src/app.py", ".env", "conf/.env.production", ".env.example"], []
    )
    flagged = {f.rel_path for f in findings}
    assert flagged == {".env", "conf/.env.production"}
    assert all(f.severity == "high" for f in findings)


def test_committed_venv_flagged() -> None:
    findings = flag_special_paths([], [".venv"])
    assert len(findings) == 1
    assert findings[0].kind == "venv-directory"
    assert findings[0].severity == "high"


def test_redact_replaces_secrets_and_counts() -> None:
    text = f"key = '{FAKE_AWS_KEY}' and other = '{FAKE_SK_KEY}'"
    redacted, count = redact(text)
    assert count == 2
    assert FAKE_AWS_KEY not in redacted
    assert FAKE_SK_KEY not in redacted
    assert "[REDACTED:aws-access-key-id]" in redacted


def test_lockfiles_skip_entropy_but_not_named_patterns() -> None:
    random_ish = "kJ8mNp2qRs5tUv9wXy3zAb6cDe1fGh4i"
    lock_content = f"hash = {random_ish}\nkey = '{FAKE_AWS_KEY}'"
    findings = scan_text("uv.lock", lock_content)
    assert "high-entropy-string" not in kinds(findings)
    assert "aws-access-key-id" in kinds(findings)


def test_url_lines_skip_entropy() -> None:
    url = "https://files.pythonhosted.org/packages/57/ba/046ceea27344560984"
    findings = scan_text("some.toml", f"source = {url}")
    assert "high-entropy-string" not in kinds(findings)


def test_entropy_flood_collapses_into_summary() -> None:
    lines = [f"blob{i} = kJ8mNp2qRs5tUv9wXy3zAb6cDe1fGh{i:02d}" for i in range(40)]
    findings = scan_text("generated.txt", "\n".join(lines))
    entropy = [f for f in findings if f.kind == "high-entropy-string"]
    assert len(entropy) == 16  # 15 individual + 1 summary
    assert "more high-entropy strings" in entropy[-1].message


def test_report_rendering_orders_high_first() -> None:
    report = SecretsReport(
        findings=flag_special_paths([".env"], [])
        + scan_text("x.txt", "blob = kJ8mNp2qRs5tUv9wXy3zAb6cDe1fGh4i")
    )
    rendered = report.render()
    assert rendered.index("env-file") < rendered.index("high-entropy-string")
    assert report.has_high_severity
