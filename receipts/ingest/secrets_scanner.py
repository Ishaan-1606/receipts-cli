"""Pre-embedding secrets scan.

This runs BEFORE any repo content is embedded or sent to a provider (ground
rule: security hygiene is a real feature). It detects likely secrets with
named regex patterns plus a Shannon-entropy check, and it calls out two
specific, common mistakes loudly: a real ``.env`` file and a committed
virtualenv directory inside the scanned content.

``redact()`` strips matched secrets so downstream code can embed or send
content without leaking them. Entropy-only findings are warnings and are NOT
redacted automatically — high-entropy strings are often legitimate (hashes,
IDs), so mangling them silently would corrupt code content.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

HIGH = "high"
WARNING = "warning"

# Named patterns for well-known credential formats. Each match is a HIGH
# finding and is redactable.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("aws-access-key-id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    # Covers OpenAI (sk-...) and Anthropic (sk-ant-...) style keys.
    ("sk-style-api-key", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b")),
    (
        "github-token",
        re.compile(
            r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b|\bgithub_pat_[A-Za-z0-9_]{22,}\b"
        ),
    ),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b")),
    ("private-key-block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "credential-assignment",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret|token|password|passwd)\s*[:=]\s*"
            r"['\"](?P<value>[^'\"\s]{8,})['\"]"
        ),
    ),
]

# Candidate tokens for the entropy check: long runs of base64/url-safe chars.
_ENTROPY_CANDIDATE = re.compile(r"\b[A-Za-z0-9+/_\-]{24,}\b")
_ENTROPY_THRESHOLD = 4.2  # pure hex tops out at 4.0, so this skips plain hashes

# Machine-generated dependency manifests are wall-to-wall hashes and URLs —
# the classic entropy false-positive source. Named patterns still run on them;
# only the entropy heuristic is skipped.
_LOCKFILE_NAMES = {
    "uv.lock",
    "poetry.lock",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "Cargo.lock",
    "Gemfile.lock",
    "composer.lock",
    "go.sum",
}

# Past this many entropy findings in one file, collapse the rest into a single
# summary finding — a flood of them means machine-generated content, and 900
# identical warnings would bury the real ones.
_MAX_ENTROPY_FINDINGS_PER_FILE = 15

_SAFE_ENV_EXAMPLE_NAMES = {".env.example", ".env.sample", ".env.template"}


@dataclass(frozen=True)
class SecretFinding:
    rel_path: str
    line: int  # 1-based; 0 for file/directory-level findings
    kind: str
    severity: str
    message: str


@dataclass
class SecretsReport:
    findings: list[SecretFinding] = field(default_factory=list)

    @property
    def high_severity(self) -> list[SecretFinding]:
        return [f for f in self.findings if f.severity == HIGH]

    @property
    def has_high_severity(self) -> bool:
        return bool(self.high_severity)

    def render(self) -> str:
        if not self.findings:
            return "Secrets scan: nothing suspicious found."
        lines = [f"Secrets scan: {len(self.findings)} finding(s)."]
        for f in sorted(self.findings, key=lambda f: (f.severity != HIGH, f.rel_path)):
            location = f"{f.rel_path}:{f.line}" if f.line else f.rel_path
            marker = "!!" if f.severity == HIGH else " !"
            lines.append(f"  {marker} [{f.kind}] {location} - {f.message}")
        return "\n".join(lines)


def _shannon_entropy(token: str) -> float:
    counts = Counter(token)
    length = len(token)
    return -sum(
        (count / length) * math.log2(count / length) for count in counts.values()
    )


def _is_env_file(rel_path: str) -> bool:
    name = rel_path.rsplit("/", 1)[-1]
    if name in _SAFE_ENV_EXAMPLE_NAMES:
        return False
    return name == ".env" or name.startswith(".env.")


def scan_text(rel_path: str, text: str) -> list[SecretFinding]:
    """Scan one file's text for likely secrets."""
    findings: list[SecretFinding] = []
    entropy_enabled = rel_path.rsplit("/", 1)[-1] not in _LOCKFILE_NAMES
    entropy_findings = 0
    entropy_overflow = 0
    for line_no, line in enumerate(text.splitlines(), start=1):
        matched_spans: list[tuple[int, int]] = []
        for kind, pattern in _PATTERNS:
            for match in pattern.finditer(line):
                matched_spans.append(match.span())
                findings.append(
                    SecretFinding(
                        rel_path=rel_path,
                        line=line_no,
                        kind=kind,
                        severity=HIGH,
                        message="Likely credential; it will be redacted before "
                        "any content leaves this machine.",
                    )
                )
        if not entropy_enabled or "://" in line:
            continue  # lockfile or URL line: named patterns only
        for match in _ENTROPY_CANDIDATE.finditer(line):
            span = match.span()
            if any(s <= span[0] and span[1] <= e for s, e in matched_spans):
                continue  # already reported by a named pattern
            token = match.group()
            if _shannon_entropy(token) >= _ENTROPY_THRESHOLD:
                if entropy_findings >= _MAX_ENTROPY_FINDINGS_PER_FILE:
                    entropy_overflow += 1
                    continue
                entropy_findings += 1
                findings.append(
                    SecretFinding(
                        rel_path=rel_path,
                        line=line_no,
                        kind="high-entropy-string",
                        severity=WARNING,
                        message="High-entropy string - double-check this is not "
                        "a real secret.",
                    )
                )
    if entropy_overflow:
        findings.append(
            SecretFinding(
                rel_path=rel_path,
                line=0,
                kind="high-entropy-string",
                severity=WARNING,
                message=f"...plus {entropy_overflow} more high-entropy strings "
                "in this file - it looks machine-generated; review it once "
                "rather than string by string.",
            )
        )
    return findings


def flag_special_paths(
    file_rel_paths: Iterable[str], venv_dirs: Iterable[str]
) -> list[SecretFinding]:
    """File/directory-level red flags: real .env files and committed venvs."""
    findings: list[SecretFinding] = []
    for rel_path in file_rel_paths:
        if _is_env_file(rel_path):
            findings.append(
                SecretFinding(
                    rel_path=rel_path,
                    line=0,
                    kind="env-file",
                    severity=HIGH,
                    message="A real .env file is part of the scanned content. "
                    "If this repo is shared or public, rotate every key in it "
                    "and add .env to .gitignore.",
                )
            )
    for rel_path in venv_dirs:
        findings.append(
            SecretFinding(
                rel_path=rel_path,
                line=0,
                kind="venv-directory",
                severity=HIGH,
                message="A virtualenv is part of the scanned content - it "
                "doesn't belong in a repo. Add it to .gitignore and remove it "
                "from version control.",
            )
        )
    return findings


def redact(text: str) -> tuple[str, int]:
    """Replace every named-pattern match with a [REDACTED:<kind>] marker.

    Returns the redacted text and the number of replacements. Entropy-only
    findings are intentionally left alone (see module docstring).
    """
    total = 0
    for kind, pattern in _PATTERNS:
        text, count = pattern.subn(f"[REDACTED:{kind}]", text)
        total += count
    return text, total
