"""Keyword gap analysis tests."""

from __future__ import annotations

import json

from receipts.ingest.artifact_extractor import Artifact
from receipts.llm.fake_provider import FakeProvider
from receipts.resume.tex_parser import (
    ParsedResume,
    ResumeBullet,
    ResumeEntry,
    ResumeSection,
)
from receipts.verify.kb import KnowledgeBase
from receipts.verify.keyword_gap import analyze_gap


def _mini_resume():
    return ParsedResume(
        name="Test",
        sections=[
            ResumeSection(
                name="Experience",
                entries=[
                    ResumeEntry(
                        heading="Engineer at Acme",
                        date="2025",
                        bullets=[
                            ResumeBullet(
                                text="Built APIs with FastAPI and PostgreSQL.",
                                raw_tex="...",
                            ),
                        ],
                    )
                ],
            )
        ],
    )


def _kb_with_fastapi(tmp_path, provider):
    kb = KnowledgeBase(tmp_path / "kb")
    artifacts = [
        Artifact(
            rel_path="app/main.py",
            language="python",
            kind="function",
            name="main",
            start_line=1,
            end_line=5,
            code="from fastapi import FastAPI\napp = FastAPI()",
            token_estimate=10,
        ),
        Artifact(
            rel_path="app/docker.py",
            language="python",
            kind="function",
            name="build",
            start_line=1,
            end_line=5,
            code="import docker\nclient = docker.from_env()",
            token_estimate=10,
        ),
    ]
    kb.add_artifacts(artifacts, provider)
    return kb


def test_extracts_keywords_and_checks_resume(tmp_path):
    jd_keywords = json.dumps(["FastAPI", "Docker", "Kubernetes"])
    provider = FakeProvider(responses=[jd_keywords])
    kb = _kb_with_fastapi(tmp_path, provider)
    resume = _mini_resume()

    report = analyze_gap(
        "We need FastAPI, Docker, Kubernetes",
        resume,
        kb,
        provider,
        distance_threshold=2.0,
    )

    assert len(report.items) == 3
    fastapi = next(i for i in report.items if i.keyword == "FastAPI")
    assert fastapi.in_resume is True


def test_addable_property(tmp_path):
    jd_keywords = json.dumps(["Docker"])
    provider = FakeProvider(responses=[jd_keywords])
    kb = _kb_with_fastapi(tmp_path, provider)
    resume = _mini_resume()

    report = analyze_gap(
        "Need Docker skills",
        resume,
        kb,
        provider,
        distance_threshold=2.0,
    )

    assert len(report.addable) == 1
    assert report.addable[0].keyword == "Docker"


def test_gaps_property(tmp_path):
    jd_keywords = json.dumps(["Kubernetes"])
    provider = FakeProvider(responses=[jd_keywords])
    kb = KnowledgeBase(tmp_path / "kb")
    resume = _mini_resume()

    report = analyze_gap(
        "Need Kubernetes",
        resume,
        kb,
        provider,
        distance_threshold=0.0,
    )

    assert len(report.gaps) == 1
    assert report.gaps[0].keyword == "Kubernetes"


def test_empty_jd_returns_empty_report(tmp_path):
    provider = FakeProvider(responses=["not json at all"])
    kb = KnowledgeBase(tmp_path / "kb")
    resume = _mini_resume()

    report = analyze_gap("", resume, kb, provider)

    assert report.items == []
    assert report.completion is not None


def test_ungrounded_property(tmp_path):
    jd_keywords = json.dumps(["FastAPI"])
    provider = FakeProvider(responses=[jd_keywords])
    kb = KnowledgeBase(tmp_path / "kb")
    resume = _mini_resume()

    report = analyze_gap(
        "Need FastAPI",
        resume,
        kb,
        provider,
        distance_threshold=0.0,
    )

    assert len(report.ungrounded) == 1
    assert report.ungrounded[0].keyword == "FastAPI"


def test_suggestion_text_varies_by_status(tmp_path):
    jd_keywords = json.dumps(["FastAPI", "Docker"])
    provider = FakeProvider(responses=[jd_keywords])
    kb = _kb_with_fastapi(tmp_path, provider)
    resume = _mini_resume()

    report = analyze_gap("jd text", resume, kb, provider, distance_threshold=2.0)

    fastapi = next(i for i in report.items if i.keyword == "FastAPI")
    docker = next(i for i in report.items if i.keyword == "Docker")

    assert "backed by code" in fastapi.suggestion
    assert "consider adding" in docker.suggestion
