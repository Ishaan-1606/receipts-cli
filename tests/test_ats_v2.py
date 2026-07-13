"""ATS scorer v2 tests — phrases, graded verbs, vague quantifiers, curve."""

from __future__ import annotations

from receipts.ats.scorer import (
    BulletScore,
    _action_verb_score,
    _keyword_match_score,
    _quantification_score,
)

# --- Multi-word phrase matching ---------------------------------------------


def test_phrase_matched_verbatim():
    jd = "We need experience with REST APIs and GitHub Actions."
    resume = "Built REST APIs and CI pipelines with GitHub Actions."

    result = _keyword_match_score(jd, resume)

    assert result.score >= 80
    assert "rest apis" not in result.detail.lower().split("missing:")[-1]


def test_missing_phrase_reported_whole():
    jd = "We need experience with GitHub Actions and Docker."
    resume = "Built things with Docker."

    result = _keyword_match_score(jd, resume)

    assert "github actions" in result.detail.lower()


def test_phrase_parts_not_double_counted():
    # "rest" and "apis" alone must not appear as separate missing keywords
    jd = "Experience building REST APIs is required."
    resume = "I have built many things."

    result = _keyword_match_score(jd, resume)
    missing_part = result.detail.lower().split("missing:")[-1]

    assert "rest apis" in missing_part
    assert " apis," not in missing_part and not missing_part.strip().startswith("apis")


def test_known_tech_phrase_from_registry():
    jd = "Must know Docker Compose and Tailwind CSS."
    resume = "Styled with Tailwind CSS, orchestrated via Docker Compose."

    result = _keyword_match_score(jd, resume)

    assert result.score >= 90


def test_coverage_curve_rewards_realistic_match():
    # ~70% coverage should score well above 70 with the 1.15 curve
    jd = "Python Docker PostgreSQL Redis Kubernetes FastAPI React"
    resume = "Python Docker PostgreSQL Redis FastAPI"  # 5/7 tech

    result = _keyword_match_score(jd, resume)

    assert result.score >= 75


# --- Graded action verbs ------------------------------------------------------


def _b(text: str, strong: bool = False) -> BulletScore:
    return BulletScore(
        text=text,
        section="Projects",
        has_action_verb=strong,
        has_number=False,
        word_count=len(text.split()),
    )


def test_neutral_starter_gets_partial_credit():
    bullets = [_b("Languages: Python, SQL, TypeScript")]  # noun-led, not weak
    result = _action_verb_score(bullets)

    assert 30 <= result.score <= 50  # neutral credit, not zero


def test_weak_starter_gets_zero_credit():
    bullets = [_b("Worked on various features")]
    result = _action_verb_score(bullets)

    assert result.score == 0
    assert "weak starter" in result.detail


def test_all_strong_still_100():
    bullets = [
        _b("Architected the system", strong=True),
        _b("Deployed the services", strong=True),
    ]
    assert _action_verb_score(bullets).score == 100


def test_overused_verb_penalized():
    bullets = [
        _b("Developed the API", strong=True),
        _b("Developed the frontend", strong=True),
        _b("Developed the database", strong=True),
    ]
    result = _action_verb_score(bullets)

    assert result.score == 95  # 100 - 5 repeat penalty
    assert "Overused: developed" in result.detail


def test_varied_strong_verbs_not_penalized():
    bullets = [
        _b("Developed the API", strong=True),
        _b("Architected the frontend", strong=True),
        _b("Deployed the database", strong=True),
    ]
    result = _action_verb_score(bullets)

    assert result.score == 100
    assert "Overused" not in result.detail


# --- Vague quantifier detection ----------------------------------------------


def test_vague_quantifiers_flagged():
    bullets = [
        BulletScore(
            "Improved several features across many modules", "Projects", True, False, 7
        ),
    ]
    result = _quantification_score(bullets)

    assert "vague quantifiers" in result.detail


def test_quantified_bullet_not_flagged_for_vague():
    bullets = [
        BulletScore("Improved 12 features significantly", "Projects", True, True, 5),
    ]
    result = _quantification_score(bullets)

    assert "vague quantifiers" not in result.detail
