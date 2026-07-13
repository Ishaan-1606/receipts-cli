"""Code metrics miner tests — provable counts with provenance, zero LLM."""

from __future__ import annotations

from pathlib import Path

from receipts.mine.code_metrics import CodeFacts, mine_code_facts

ROUTES_PY = """from fastapi import APIRouter

router = APIRouter()


@router.get("/journals")
def list_journals():
    return []


@router.post("/journals")
def create_journal():
    return {}


@router.delete("/journals/{id}")
def delete_journal(id: int):
    return {}
"""

MODELS_PY = """from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class Journal(Base):
    __tablename__ = "journals"


class Mood(Base):
    __tablename__ = "moods"
"""

MIGRATION_PY = '''"""add mood table"""

def upgrade():
    pass
'''

COMPONENT_TSX = """export default function ChatWindow() {
  return <div />;
}

export const MoodForm = () => <form />;

const helper = () => 42;
"""

TESTS_PY = """def test_create_journal():
    assert True


def test_delete_journal():
    assert True
"""

SERVICE_PY = "class JournalService:\n    pass\n"


def _build_repo(root: Path) -> Path:
    (root / "backend" / "app" / "routes").mkdir(parents=True)
    (root / "backend" / "app" / "models").mkdir(parents=True)
    (root / "backend" / "app" / "services").mkdir(parents=True)
    (root / "backend" / "alembic" / "versions").mkdir(parents=True)
    (root / "frontend" / "src").mkdir(parents=True)
    (root / "tests").mkdir()

    (root / "backend" / "app" / "routes" / "journal.py").write_text(
        ROUTES_PY, encoding="utf-8"
    )
    (root / "backend" / "app" / "models" / "journal.py").write_text(
        MODELS_PY, encoding="utf-8"
    )
    (root / "backend" / "alembic" / "versions" / "001_add_mood.py").write_text(
        MIGRATION_PY, encoding="utf-8"
    )
    (root / "backend" / "app" / "services" / "journal_service.py").write_text(
        SERVICE_PY, encoding="utf-8"
    )
    (root / "frontend" / "src" / "ChatWindow.tsx").write_text(
        COMPONENT_TSX, encoding="utf-8"
    )
    (root / "tests" / "test_journal.py").write_text(TESTS_PY, encoding="utf-8")
    return root


def test_counts_api_routes(tmp_path):
    facts = mine_code_facts(_build_repo(tmp_path))
    routes = facts.metric("api_routes")
    assert routes is not None
    assert routes.count == 3
    assert any("journal.py" in f for f in routes.files)


def test_counts_db_models(tmp_path):
    facts = mine_code_facts(_build_repo(tmp_path))
    models = facts.metric("db_models")
    # Base(DeclarativeBase) doesn't count; Journal(Base) and Mood(Base) do
    assert models.count == 2


def test_counts_migrations(tmp_path):
    facts = mine_code_facts(_build_repo(tmp_path))
    assert facts.metric("migrations").count == 1


def test_counts_ui_components(tmp_path):
    facts = mine_code_facts(_build_repo(tmp_path))
    components = facts.metric("ui_components")
    # ChatWindow and MoodForm; lowercase `helper` excluded
    assert components.count == 2


def test_counts_tests(tmp_path):
    facts = mine_code_facts(_build_repo(tmp_path))
    assert facts.metric("tests").count == 2


def test_counts_service_modules(tmp_path):
    facts = mine_code_facts(_build_repo(tmp_path))
    assert facts.metric("service_modules").count == 1


def test_languages_tracked(tmp_path):
    facts = mine_code_facts(_build_repo(tmp_path))
    assert "Python" in facts.languages
    assert "TypeScript" in facts.languages
    assert facts.languages["Python"] > 0


def test_summary_lines_readable(tmp_path):
    facts = mine_code_facts(_build_repo(tmp_path))
    lines = facts.summary_lines()
    assert any("API route" in ln for ln in lines)
    assert any("Languages:" in ln for ln in lines)


def test_prompt_facts_contains_counts_and_provenance(tmp_path):
    facts = mine_code_facts(_build_repo(tmp_path))
    prompt = facts.prompt_facts()
    assert "3 api route" in prompt.lower()
    assert "journal.py" in prompt


def test_empty_folder_no_crash(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    facts = mine_code_facts(empty)
    assert isinstance(facts, CodeFacts)
    assert all(m.count == 0 for m in facts.metrics)
