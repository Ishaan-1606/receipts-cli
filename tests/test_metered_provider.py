"""Metered provider tests — every LLM call lands in the token ledger."""

from __future__ import annotations

from unittest import mock

from receipts.ledger.token_ledger import TokenLedger
from receipts.llm.factory import get_provider
from receipts.llm.fake_provider import FakeProvider
from receipts.llm.metered import MeteredProvider


def _metered(tmp_path):
    inner = FakeProvider()
    ledger = TokenLedger(db_path=tmp_path / "ledger.db")
    return inner, ledger, MeteredProvider(inner, ledger)


def test_complete_is_logged(tmp_path):
    inner, ledger, provider = _metered(tmp_path)

    result = provider.complete("system", "user prompt")

    assert result.text  # the call itself worked
    summary = ledger.lifetime_summary()
    assert summary.call_count == 1
    assert summary.total_input > 0


def test_embed_is_logged_as_estimate(tmp_path):
    inner, ledger, provider = _metered(tmp_path)

    vectors = provider.embed(["some text", "more text"])

    assert len(vectors) == 2
    summary = ledger.lifetime_summary()
    assert summary.call_count == 1
    assert summary.total_output == 0


def test_name_forwarded(tmp_path):
    _, _, provider = _metered(tmp_path)
    assert provider.name == "fake"


def test_attribute_reads_and_writes_forwarded(tmp_path):
    inner, _, provider = _metered(tmp_path)

    cb = lambda reason, wait: None  # noqa: E731
    provider.wait_callback = cb

    assert inner.wait_callback is cb
    assert provider.wait_callback is cb


def test_ledger_failure_does_not_break_call(tmp_path):
    inner = FakeProvider()
    bad_ledger = mock.Mock()
    bad_ledger.log.side_effect = RuntimeError("disk full")
    provider = MeteredProvider(inner, bad_ledger)

    result = provider.complete("system", "user")

    assert result.text  # call survived the ledger explosion


def test_factory_wraps_real_providers(monkeypatch):
    monkeypatch.setenv("RECEIPTS_PROVIDER", "ollama")
    provider = get_provider(verify=False)
    assert isinstance(provider, MeteredProvider)


def test_factory_leaves_fake_unmetered(monkeypatch):
    monkeypatch.setenv("RECEIPTS_PROVIDER", "fake")
    provider = get_provider(verify=False)
    assert isinstance(provider, FakeProvider)
    assert not isinstance(provider, MeteredProvider)
