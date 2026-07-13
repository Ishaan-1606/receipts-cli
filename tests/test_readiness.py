"""Readiness store tests — AMA session persistence and trends."""

from __future__ import annotations

from receipts.ama.interviewer import InterviewRound
from receipts.prep.readiness import ReadinessStore, readiness_delta


def _round(
    bullet: str = "Built 12 services.",
    section: str = "Projects",
    held_up: bool = True,
) -> InterviewRound:
    return InterviewRound(
        bullet_text=bullet,
        section=section,
        heading="X",
        verdict="plausible",
        question="How?",
        answer="Like this.",
        follow_up="Why?",
        follow_up_answer="Because.",
        held_up=held_up,
        assessment="fine" if held_up else "vague answer",
    )


def _store(tmp_path) -> ReadinessStore:
    return ReadinessStore(db_path=tmp_path / "readiness.db")


def test_save_and_load_session(tmp_path):
    store = _store(tmp_path)
    sid = store.save_session(
        [_round(), _round(held_up=False)],
        resume_name="ISHAAN SHARMA",
        source="./oml",
    )

    sessions = store.sessions()
    store.close()

    assert sid
    assert len(sessions) == 1
    s = sessions[0]
    assert s.resume_name == "ISHAAN SHARMA"
    assert s.total_rounds == 2
    assert s.held_rounds == 1
    assert s.ratio == 0.5


def test_sessions_ordered_oldest_first(tmp_path):
    store = _store(tmp_path)
    store.save_session([_round(held_up=False)], resume_name="A")
    store.save_session([_round(), _round()], resume_name="A")

    sessions = store.sessions()
    store.close()

    assert len(sessions) == 2
    assert sessions[0].ratio == 0.0
    assert sessions[1].ratio == 1.0


def test_readiness_delta(tmp_path):
    store = _store(tmp_path)
    store.save_session([_round(held_up=False), _round()], resume_name="A")
    store.save_session([_round(), _round()], resume_name="A")

    delta = readiness_delta(store.sessions())
    store.close()

    assert delta == (1.0, 0.5)


def test_readiness_delta_needs_two_sessions(tmp_path):
    store = _store(tmp_path)
    store.save_session([_round()], resume_name="A")
    assert readiness_delta(store.sessions()) is None
    store.close()


def test_section_stats(tmp_path):
    store = _store(tmp_path)
    store.save_session(
        [
            _round(section="Projects", held_up=True),
            _round(section="Projects", held_up=False),
            _round(section="Experience", held_up=False),
        ],
        resume_name="A",
    )

    session = store.sessions()[0]
    store.close()

    by_name = {s.section: s for s in session.sections}
    assert by_name["Projects"].held == 1
    assert by_name["Projects"].total == 2
    assert by_name["Experience"].ratio == 0.0


def test_weakest_section(tmp_path):
    store = _store(tmp_path)
    store.save_session(
        [
            _round(section="Projects", held_up=True),
            _round(section="Skills", held_up=False),
        ],
        resume_name="A",
    )

    weakest = store.weakest_section()
    store.close()

    assert weakest is not None
    assert weakest.section == "Skills"


def test_weakest_section_empty_store(tmp_path):
    store = _store(tmp_path)
    assert store.weakest_section() is None
    store.close()


def test_weak_spots_only_failed_rounds(tmp_path):
    store = _store(tmp_path)
    store.save_session(
        [
            _round(bullet="good bullet", held_up=True),
            _round(bullet="bad bullet", held_up=False),
        ],
        resume_name="A",
    )

    spots = store.weak_spots()
    store.close()

    assert len(spots) == 1
    assert spots[0].bullet_text == "bad bullet"
    assert spots[0].assessment == "vague answer"


def test_sessions_filter_by_resume(tmp_path):
    store = _store(tmp_path)
    store.save_session([_round()], resume_name="Alice")
    store.save_session([_round()], resume_name="Bob")

    assert len(store.sessions(resume_name="Alice")) == 1
    assert len(store.sessions()) == 2
    store.close()
