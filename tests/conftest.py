"""Shared fixtures.

The "fixture repo" required by the Phase 1 spec (a repo with a fake .env and
a committed .venv) is built on the fly in tmp_path instead of being checked
into tests/fixtures. Committing it for real would trip pre-commit's
detect-private-key hook, confuse this repo's own .gitignore (.venv/), and put
fake secrets in git history — the exact mistakes this project warns about.
"""

from __future__ import annotations

from pathlib import Path

import pytest

# Deliberately fake credentials, assembled so no real-looking literal exists.
FAKE_AWS_KEY = "AKIA" + "IOSFODNN7EXAMPLE"
FAKE_ENV_CONTENT = f'DATABASE_PASSWORD="s3cr3t-fixture-pw"\nAWS_KEY={FAKE_AWS_KEY}\n'

CALCULATOR_PY = '''"""A tiny calculator module."""


def add(a: float, b: float) -> float:
    """Add two numbers."""
    return a + b


class Calculator:
    """Keeps a running total."""

    def __init__(self) -> None:
        self.total = 0.0

    def accumulate(self, value: float) -> float:
        self.total += value
        return self.total
'''

APP_JS = """function greet(name) {
  return `hello ${name}`;
}

class Greeter {
  constructor(name) {
    this.name = name;
  }
}
"""


def build_fixture_repo(root: Path) -> Path:
    """Create the standard fixture codebase under ``root`` and return it."""
    (root / "src").mkdir(parents=True)
    (root / "src" / "calculator.py").write_text(CALCULATOR_PY, encoding="utf-8")
    (root / "src" / "app.js").write_text(APP_JS, encoding="utf-8")
    (root / "README.md").write_text("# Fixture project\n", encoding="utf-8")
    (root / ".gitignore").write_text("*.log\nignored_dir/\n", encoding="utf-8")

    # Files that SHOULD be excluded by the .gitignore walk.
    (root / "debug.log").write_text("log line\n", encoding="utf-8")
    (root / "ignored_dir").mkdir()
    (root / "ignored_dir" / "hidden.txt").write_text("hidden\n", encoding="utf-8")

    # The two committed-by-mistake red flags the secrets scanner must catch.
    (root / ".env").write_text(FAKE_ENV_CONTENT, encoding="utf-8")
    venv_dir = root / ".venv"
    (venv_dir / "Lib" / "site-packages").mkdir(parents=True)
    (venv_dir / "pyvenv.cfg").write_text("home = C:/Python\n", encoding="utf-8")
    (venv_dir / "Lib" / "site-packages" / "junk.py").write_text(
        "JUNK = 1\n", encoding="utf-8"
    )

    # A binary file and a fake .git dir, both of which the scanner must skip.
    (root / "data.bin").write_bytes(b"\x00\x01\x02binary")
    (root / ".git" / "objects").mkdir(parents=True)
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

    return root


@pytest.fixture()
def fixture_repo(tmp_path: Path) -> Path:
    return build_fixture_repo(tmp_path / "fixture_repo")
