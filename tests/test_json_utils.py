"""Loose JSON parsing tests — recover real JSON, never invent it."""

from __future__ import annotations

import pytest

from receipts.llm.json_utils import parse_json_loose


def test_plain_json():
    assert parse_json_loose('{"a": 1}') == {"a": 1}


def test_plain_array():
    assert parse_json_loose('["x", "y"]') == ["x", "y"]


def test_markdown_fenced_json():
    text = '```json\n{"verdict": "verified"}\n```'
    assert parse_json_loose(text) == {"verdict": "verified"}


def test_markdown_fence_without_language():
    text = '```\n{"a": 1}\n```'
    assert parse_json_loose(text) == {"a": 1}


def test_prose_before_json():
    text = 'Here is my analysis:\n{"verdict": "plausible", "explanation": "ok"}'
    assert parse_json_loose(text)["verdict"] == "plausible"


def test_prose_around_array():
    text = 'The skills are: ["Python", "Docker"] as requested.'
    assert parse_json_loose(text) == ["Python", "Docker"]


def test_empty_raises():
    with pytest.raises(ValueError):
        parse_json_loose("")


def test_no_json_raises():
    with pytest.raises((ValueError, Exception)):
        parse_json_loose("just some prose with no json at all")


def test_broken_json_raises():
    with pytest.raises(ValueError):  # JSONDecodeError subclasses ValueError
        parse_json_loose('{"unclosed": ')


def test_nested_braces_survive():
    text = 'note: {"outer": {"inner": [1, 2]}} done'
    assert parse_json_loose(text) == {"outer": {"inner": [1, 2]}}
