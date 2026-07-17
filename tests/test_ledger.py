"""Token ledger tests — all offline, uses temp SQLite databases."""

from __future__ import annotations

from pathlib import Path

from receipts.ledger.pricing_table import cost_estimate
from receipts.ledger.token_ledger import TokenLedger
from receipts.llm.provider import CompletionResult


def _completion(
    provider: str = "fake",
    model: str = "fake-model",
    input_tokens: int = 100,
    output_tokens: int = 50,
) -> CompletionResult:
    return CompletionResult(
        text="test",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        provider=provider,
        model=model,
        tokens_estimated=True,
    )


def test_log_and_session_summary(tmp_path: Path) -> None:
    ledger = TokenLedger(db_path=tmp_path / "test.db", session_id="s1")
    ledger.log(_completion(input_tokens=100, output_tokens=50))
    ledger.log(_completion(input_tokens=200, output_tokens=100))

    summary = ledger.session_summary()

    assert summary.session_id == "s1"
    assert summary.total_input == 300
    assert summary.total_output == 150
    assert summary.call_count == 2
    ledger.close()


def test_lifetime_summary_spans_sessions(tmp_path: Path) -> None:
    db = tmp_path / "test.db"
    l1 = TokenLedger(db_path=db, session_id="s1")
    l1.log(_completion(input_tokens=100, output_tokens=50))
    l1.close()

    l2 = TokenLedger(db_path=db, session_id="s2")
    l2.log(_completion(input_tokens=200, output_tokens=100))
    lifetime = l2.lifetime_summary()

    assert lifetime.total_input == 300
    assert lifetime.total_output == 150
    assert lifetime.call_count == 2
    assert lifetime.session_count == 2
    l2.close()


def test_last_session_summary_returns_latest(tmp_path: Path) -> None:
    db = tmp_path / "test.db"
    l1 = TokenLedger(db_path=db, session_id="s1")
    l1.log(_completion(input_tokens=100, output_tokens=50))
    l1.close()

    l2 = TokenLedger(db_path=db, session_id="s2")
    l2.log(_completion(input_tokens=200, output_tokens=100))
    l2.log(_completion(input_tokens=10, output_tokens=5))
    l2.close()

    # A fresh instance (like the `receipts ledger` command) still finds s2.
    l3 = TokenLedger(db_path=db, session_id="s3")
    latest = l3.last_session_summary()
    l3.close()

    assert latest is not None
    assert latest.session_id == "s2"
    assert latest.total_input == 210
    assert latest.total_output == 105
    assert latest.call_count == 2


def test_last_session_summary_empty_db(tmp_path: Path) -> None:
    ledger = TokenLedger(db_path=tmp_path / "empty.db")
    assert ledger.last_session_summary() is None
    ledger.close()


def test_model_breakdown_groups_and_sorts(tmp_path: Path) -> None:
    ledger = TokenLedger(db_path=tmp_path / "test.db", session_id="s1")
    ledger.log(_completion(model="small", input_tokens=10, output_tokens=5))
    ledger.log(_completion(model="big", input_tokens=1000, output_tokens=500))
    ledger.log(_completion(model="small", input_tokens=20, output_tokens=10))
    rows = ledger.model_breakdown()
    ledger.close()

    assert [r.model for r in rows] == ["big", "small"]  # heaviest first
    small = rows[1]
    assert small.call_count == 2
    assert small.total_input == 30
    assert small.total_output == 15


def test_empty_ledger_summary(tmp_path: Path) -> None:
    ledger = TokenLedger(db_path=tmp_path / "empty.db")
    lifetime = ledger.lifetime_summary()

    assert lifetime.call_count == 0
    assert lifetime.total_cost == 0.0
    ledger.close()


def test_cost_estimate_ollama_is_free() -> None:
    cost = cost_estimate("ollama", "llama3:8b", 10000, 5000)
    assert cost == 0.0


def test_cost_estimate_paid_provider() -> None:
    cost = cost_estimate("openai", "gpt-4o-mini", 1000, 1000)
    assert cost > 0.0


def test_cost_estimate_unknown_model_is_zero() -> None:
    cost = cost_estimate("openai", "unknown-model-xyz", 1000, 1000)
    assert cost == 0.0


def test_log_records_cost(tmp_path: Path) -> None:
    ledger = TokenLedger(db_path=tmp_path / "cost.db")
    entry = ledger.log(
        _completion(
            provider="openai",
            model="gpt-4o-mini",
            input_tokens=1000,
            output_tokens=500,
        )
    )
    assert entry.cost_usd > 0.0
    ledger.close()
