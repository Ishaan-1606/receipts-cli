"""PDF/plain-text resume parsing — the friction killer.

Two layers: parse_text heuristics tested on controlled text, and a real
round-trip (HTML → PDF via xhtml2pdf → text via pypdf → structure) so the
whole pipeline is exercised without committing a binary fixture.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from receipts.errors import ReceiptsError
from receipts.llm.fake_provider import FakeProvider
from receipts.resume.claim_extractor import extract_claims
from receipts.resume.loader import load_resume
from receipts.resume.pdf_parser import parse_pdf, parse_text

SAMPLE_TEXT = """\
JANE DOE
jane@example.com | +1 555 0100 | github.com/janedoe

EDUCATION
Some University | B.Tech Computer Science | 2021 - 2025

PROJECTS
Cool Project | Jan 2024 - May 2024
• Built a REST API with FastAPI and PostgreSQL serving 20 endpoints.
• Reduced p95 latency by 40% with Redis caching and
  connection pooling.

EXPERIENCE
Acme Corp — Software Intern
May 2024 - Aug 2024
• Shipped a Kotlin Android feature used by 10,000 users.

SKILLS
Languages: Python, SQL, Kotlin
Backend: FastAPI, PostgreSQL, Redis
"""


def test_parse_text_structure() -> None:
    resume = parse_text(SAMPLE_TEXT)

    assert resume.name == "JANE DOE"
    names = [s.name for s in resume.sections]
    assert names == ["EDUCATION", "PROJECTS", "EXPERIENCE", "SKILLS"]

    projects = resume.sections[1]
    assert projects.entries[0].heading.startswith("Cool Project")
    assert projects.entries[0].date == "2024"
    assert len(projects.entries[0].bullets) == 2
    # The wrapped second bullet was rejoined into one.
    assert "connection pooling" in projects.entries[0].bullets[1].text

    experience = resume.sections[2]
    # Heading + date line merged into one heading.
    assert "Acme Corp" in experience.entries[0].heading
    assert "2024" in experience.entries[0].heading
    assert len(experience.entries[0].bullets) == 1


def test_parse_text_skills_lines_become_entries() -> None:
    resume = parse_text(SAMPLE_TEXT)
    skills = resume.sections[3]
    headings = [e.heading for e in skills.entries]
    assert "Languages: Python, SQL, Kotlin" in headings
    assert "Backend: FastAPI, PostgreSQL, Redis" in headings
    # Heading-only entries surface through all_items for claim extraction.
    items = [b.text for _, _, b in resume.all_items]
    assert "Languages: Python, SQL, Kotlin" in items


def test_parse_text_feeds_claim_extractor() -> None:
    """The whole point: PDFs flow into the same claim pipeline as .tex."""
    resume = parse_text(SAMPLE_TEXT)
    claims = extract_claims(resume)

    values = {c.value for c in claims}
    assert any("FastAPI" in v for v in values)
    assert any("40%" in v or "40" in v for v in values)
    sections = {c.section for c in claims}
    assert "PROJECTS" in sections and "SKILLS" in sections


def test_parse_text_rejects_sectionless_text() -> None:
    with pytest.raises(ReceiptsError, match="sections"):
        parse_text("just some random words\nwith no resume structure\n" * 20)


def _sample_pdf_bytes() -> bytes:
    from xhtml2pdf import pisa

    html = """
    <h1>JANE DOE</h1>
    <p>jane@example.com | github.com/janedoe</p>
    <h2>PROJECTS</h2>
    <p>Cool Project | Jan 2024 - May 2024</p>
    <ul>
      <li>Built a REST API with FastAPI and PostgreSQL serving 20 endpoints.</li>
      <li>Reduced p95 latency by 40% with Redis caching.</li>
    </ul>
    <h2>SKILLS</h2>
    <p>Languages: Python, SQL</p>
    """
    buf = io.BytesIO()
    pisa.CreatePDF(html, dest=buf)
    return buf.getvalue()


def test_parse_pdf_roundtrip(tmp_path: Path) -> None:
    pdf_path = tmp_path / "resume.pdf"
    pdf_path.write_bytes(_sample_pdf_bytes())

    resume = parse_pdf(pdf_path)

    assert resume.name == "JANE DOE"
    section_names = [s.name for s in resume.sections]
    assert "PROJECTS" in section_names and "SKILLS" in section_names
    projects = next(s for s in resume.sections if s.name == "PROJECTS")
    bullet_text = " ".join(b.text for e in projects.entries for b in e.bullets)
    assert "FastAPI" in bullet_text
    assert "40%" in bullet_text


def test_pdf_verifies_end_to_end(tmp_path: Path) -> None:
    """PDF resume → claims → KB retrieval → LLM verdict, all offline."""
    from receipts.ingest.artifact_extractor import Artifact
    from receipts.verify.kb import KnowledgeBase
    from receipts.verify.verifier import verify_claims

    pdf_path = tmp_path / "resume.pdf"
    pdf_path.write_bytes(_sample_pdf_bytes())
    resume = load_resume(pdf_path)
    claims = extract_claims(resume, sections=["PROJECTS"])
    assert claims

    provider = FakeProvider(
        responses=[
            json.dumps({"verdict": "verified", "explanation": "ok"})
            for _ in range(len(claims))
        ]
    )
    kb = KnowledgeBase(tmp_path / "kb")
    kb.add_artifacts(
        [
            Artifact(
                rel_path="app/api.py",
                language="python",
                kind="function",
                name="create_app",
                start_line=1,
                end_line=9,
                code="from fastapi import FastAPI\napp = FastAPI()",
                token_estimate=12,
            )
        ],
        provider,
    )

    results = verify_claims(claims, kb, provider, distance_threshold=2.0)
    assert results
    assert any(r.llm_used for r in results)


def test_scanned_pdf_rejected_clearly(tmp_path: Path) -> None:
    """A PDF with no text layer must fail with guidance, never a guess."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)  # image-only stand-in
    pdf_path = tmp_path / "scan.pdf"
    with pdf_path.open("wb") as fh:
        writer.write(fh)

    with pytest.raises(ReceiptsError, match="scanned/image"):
        parse_pdf(pdf_path)


def test_loader_dispatch(tmp_path: Path) -> None:
    txt = tmp_path / "resume.txt"
    txt.write_text(SAMPLE_TEXT, encoding="utf-8")
    assert load_resume(txt).name == "JANE DOE"

    weird = tmp_path / "resume.docx"
    weird.write_text("x", encoding="utf-8")
    with pytest.raises(ReceiptsError, match="Unsupported resume format"):
        load_resume(weird)
