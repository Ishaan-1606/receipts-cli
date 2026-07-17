"""SQLite-backed token/cost ledger — per-session and lifetime.

Every LLM call is logged here, even for free providers (Ollama cost = $0).
The ledger is a local file under ``~/.receipts/ledger.db`` by default.
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from receipts.ledger.pricing_table import cost_estimate
from receipts.llm.provider import CompletionResult

_DEFAULT_DB_PATH = Path.home() / ".receipts" / "ledger.db"

_CREATE_TABLE = """\
CREATE TABLE IF NOT EXISTS ledger (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    timestamp REAL NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    tokens_estimated INTEGER NOT NULL,
    cost_usd REAL NOT NULL
)"""

_CREATE_INDEX = """\
CREATE INDEX IF NOT EXISTS idx_ledger_session
ON ledger (session_id)"""

_INSERT = """\
INSERT INTO ledger
    (id, session_id, timestamp, provider, model,
     input_tokens, output_tokens, tokens_estimated, cost_usd)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"""


@dataclass(frozen=True)
class LedgerEntry:
    id: str
    session_id: str
    timestamp: float
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    tokens_estimated: bool
    cost_usd: float


@dataclass(frozen=True)
class SessionSummary:
    session_id: str
    total_input: int
    total_output: int
    total_cost: float
    call_count: int


@dataclass(frozen=True)
class LifetimeSummary:
    total_input: int
    total_output: int
    total_cost: float
    call_count: int
    session_count: int


@dataclass(frozen=True)
class ModelUsage:
    provider: str
    model: str
    call_count: int
    total_input: int
    total_output: int
    total_cost: float


class TokenLedger:
    """Append-only token/cost log backed by SQLite."""

    def __init__(
        self,
        db_path: Path | None = None,
        session_id: str | None = None,
    ) -> None:
        self.db_path = db_path or _DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.session_id = session_id or uuid.uuid4().hex[:12]
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.execute(_CREATE_TABLE)
        self._conn.execute(_CREATE_INDEX)
        self._conn.commit()
        self._session_entries: list[LedgerEntry] = []

    def log(self, result: CompletionResult) -> LedgerEntry:
        """Record a completed LLM call and return the entry."""
        cost = cost_estimate(
            result.provider,
            result.model,
            result.input_tokens,
            result.output_tokens,
        )
        entry = LedgerEntry(
            id=uuid.uuid4().hex[:16],
            session_id=self.session_id,
            timestamp=time.time(),
            provider=result.provider,
            model=result.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            tokens_estimated=result.tokens_estimated,
            cost_usd=cost,
        )
        self._conn.execute(
            _INSERT,
            (
                entry.id,
                entry.session_id,
                entry.timestamp,
                entry.provider,
                entry.model,
                entry.input_tokens,
                entry.output_tokens,
                int(entry.tokens_estimated),
                entry.cost_usd,
            ),
        )
        self._conn.commit()
        self._session_entries.append(entry)
        return entry

    def session_summary(self) -> SessionSummary:
        """Summary of the current session from in-memory entries."""
        total_in = sum(e.input_tokens for e in self._session_entries)
        total_out = sum(e.output_tokens for e in self._session_entries)
        total_cost = sum(e.cost_usd for e in self._session_entries)
        return SessionSummary(
            session_id=self.session_id,
            total_input=total_in,
            total_output=total_out,
            total_cost=total_cost,
            call_count=len(self._session_entries),
        )

    def model_breakdown(self) -> list[ModelUsage]:
        """Lifetime usage per (provider, model), heaviest first."""
        rows = self._conn.execute(
            "SELECT provider, model, COUNT(*),"
            " COALESCE(SUM(input_tokens), 0),"
            " COALESCE(SUM(output_tokens), 0),"
            " COALESCE(SUM(cost_usd), 0)"
            " FROM ledger GROUP BY provider, model"
            " ORDER BY SUM(input_tokens) + SUM(output_tokens) DESC"
        ).fetchall()
        return [
            ModelUsage(
                provider=r[0],
                model=r[1],
                call_count=r[2],
                total_input=r[3],
                total_output=r[4],
                total_cost=r[5],
            )
            for r in rows
        ]

    def last_session_summary(self) -> SessionSummary | None:
        """Summary of the most recent session recorded in the database.

        Unlike :meth:`session_summary` (this process's in-memory entries),
        this answers "what did my last run cost?" after the fact — each CLI
        invocation is its own session, so a fresh ``TokenLedger`` always has
        an empty in-memory session.
        """
        # rowid breaks timestamp ties (two calls can share a clock tick):
        # insertion order is the ground truth for "most recent".
        row = self._conn.execute(
            "SELECT session_id FROM ledger ORDER BY timestamp DESC, rowid DESC"
            " LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        sid = row[0]
        agg = self._conn.execute(
            "SELECT COALESCE(SUM(input_tokens), 0),"
            " COALESCE(SUM(output_tokens), 0),"
            " COALESCE(SUM(cost_usd), 0),"
            " COUNT(*)"
            " FROM ledger WHERE session_id = ?",
            (sid,),
        ).fetchone()
        return SessionSummary(
            session_id=sid,
            total_input=agg[0],
            total_output=agg[1],
            total_cost=agg[2],
            call_count=agg[3],
        )

    def lifetime_summary(self) -> LifetimeSummary:
        """Aggregate across all sessions from the database."""
        row = self._conn.execute(
            "SELECT COALESCE(SUM(input_tokens), 0),"
            " COALESCE(SUM(output_tokens), 0),"
            " COALESCE(SUM(cost_usd), 0),"
            " COUNT(*),"
            " COUNT(DISTINCT session_id)"
            " FROM ledger"
        ).fetchone()
        return LifetimeSummary(
            total_input=row[0],
            total_output=row[1],
            total_cost=row[2],
            call_count=row[3],
            session_count=row[4],
        )

    def close(self) -> None:
        self._conn.close()
