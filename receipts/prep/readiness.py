"""AMA session persistence and readiness tracking.

Every mock-interview session's rounds are saved to a local SQLite file
(next to the token ledger, under ``~/.receipts/``). Across sessions this
answers the questions a student actually has the week before placements:
am I improving, and which section should I drill next?
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from receipts.ama.interviewer import InterviewRound

_DEFAULT_DB_PATH = Path.home() / ".receipts" / "readiness.db"

_CREATE_SESSIONS = """\
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    timestamp REAL NOT NULL,
    resume_name TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT ''
)"""

_CREATE_ROUNDS = """\
CREATE TABLE IF NOT EXISTS rounds (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    section TEXT NOT NULL,
    heading TEXT NOT NULL,
    bullet_text TEXT NOT NULL,
    verdict TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    follow_up TEXT NOT NULL,
    follow_up_answer TEXT NOT NULL,
    held_up INTEGER NOT NULL,
    assessment TEXT NOT NULL,
    model_answer TEXT NOT NULL DEFAULT ''
)"""

_CREATE_INDEX = """\
CREATE INDEX IF NOT EXISTS idx_rounds_session ON rounds (session_id)"""


@dataclass(frozen=True)
class SectionStat:
    section: str
    held: int
    total: int

    @property
    def ratio(self) -> float:
        return self.held / self.total if self.total else 0.0


@dataclass(frozen=True)
class SessionRecord:
    session_id: str
    timestamp: float
    resume_name: str
    source: str
    total_rounds: int
    held_rounds: int
    sections: list[SectionStat] = field(default_factory=list)

    @property
    def ratio(self) -> float:
        return self.held_rounds / self.total_rounds if self.total_rounds else 0.0


@dataclass(frozen=True)
class WeakSpot:
    bullet_text: str
    section: str
    question: str
    assessment: str
    timestamp: float
    model_answer: str = ""


class ReadinessStore:
    """SQLite-backed store of mock-interview sessions."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or _DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.execute(_CREATE_SESSIONS)
        self._conn.execute(_CREATE_ROUNDS)
        self._conn.execute(_CREATE_INDEX)
        self._migrate()
        self._conn.commit()

    def _migrate(self) -> None:
        """Additive migrations for DBs created by an older version.

        New columns are added with a default so existing rows stay valid and
        older code that never wrote them keeps working.
        """
        cols = {row[1] for row in self._conn.execute("PRAGMA table_info(rounds)")}
        if "model_answer" not in cols:
            self._conn.execute(
                "ALTER TABLE rounds ADD COLUMN model_answer TEXT NOT NULL DEFAULT ''"
            )

    def save_session(
        self,
        rounds: list[InterviewRound],
        *,
        resume_name: str,
        source: str = "",
    ) -> str:
        """Persist one AMA session. Returns the session id."""
        session_id = uuid.uuid4().hex[:12]
        self._conn.execute(
            "INSERT INTO sessions (id, timestamp, resume_name, source)"
            " VALUES (?, ?, ?, ?)",
            (session_id, time.time(), resume_name, source),
        )
        for r in rounds:
            self._conn.execute(
                "INSERT INTO rounds (id, session_id, section, heading,"
                " bullet_text, verdict, question, answer, follow_up,"
                " follow_up_answer, held_up, assessment, model_answer)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    uuid.uuid4().hex[:16],
                    session_id,
                    r.section,
                    r.heading,
                    r.bullet_text,
                    r.verdict,
                    r.question,
                    r.answer,
                    r.follow_up,
                    r.follow_up_answer,
                    int(r.held_up),
                    r.assessment,
                    getattr(r, "model_answer", ""),
                ),
            )
        self._conn.commit()
        return session_id

    def sessions(self, *, resume_name: str | None = None) -> list[SessionRecord]:
        """All sessions, oldest first, with per-section held-up stats."""
        query = "SELECT id, timestamp, resume_name, source FROM sessions"
        params: tuple = ()
        if resume_name is not None:
            query += " WHERE resume_name = ?"
            params = (resume_name,)
        query += " ORDER BY timestamp"

        records: list[SessionRecord] = []
        for sid, ts, rname, source in self._conn.execute(query, params):
            rows = self._conn.execute(
                "SELECT section, SUM(held_up), COUNT(*) FROM rounds"
                " WHERE session_id = ? GROUP BY section",
                (sid,),
            ).fetchall()
            sections = [
                SectionStat(section=sec, held=int(held or 0), total=int(total))
                for sec, held, total in rows
            ]
            total = sum(s.total for s in sections)
            held = sum(s.held for s in sections)
            records.append(
                SessionRecord(
                    session_id=sid,
                    timestamp=ts,
                    resume_name=rname,
                    source=source,
                    total_rounds=total,
                    held_rounds=held,
                    sections=sections,
                )
            )
        return records

    def weakest_section(self) -> SectionStat | None:
        """The section with the lowest held-up ratio in the latest session."""
        latest = self.sessions()
        if not latest:
            return None
        sections = latest[-1].sections
        if not sections:
            return None
        return min(sections, key=lambda s: s.ratio)

    def weak_spots(self, limit: int = 20) -> list[WeakSpot]:
        """Recent rounds that did NOT hold up — the drill list."""
        rows = self._conn.execute(
            "SELECT r.bullet_text, r.section, r.question, r.assessment,"
            " s.timestamp, r.model_answer"
            " FROM rounds r JOIN sessions s ON r.session_id = s.id"
            " WHERE r.held_up = 0"
            " ORDER BY s.timestamp DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            WeakSpot(
                bullet_text=b,
                section=sec,
                question=q,
                assessment=a,
                timestamp=ts,
                model_answer=ma or "",
            )
            for b, sec, q, a, ts, ma in rows
        ]

    def close(self) -> None:
        self._conn.close()


def readiness_delta(
    sessions: list[SessionRecord],
) -> tuple[float, float] | None:
    """(latest_ratio, previous_ratio) for trend display, or None if <2."""
    if len(sessions) < 2:
        return None
    return sessions[-1].ratio, sessions[-2].ratio
