"""Sending and answering surveys (SV2; ADM-073, PRT-012, D-191): the pure rules."""

from datetime import UTC, datetime, timedelta

from app.modules.work_items.domain.survey_sending import (
    LINK_DAYS_MAX,
    SendFacts,
    answer_problems,
    decide,
    expires_at,
    new_token,
    normalise,
    token_hash,
)

NOW = datetime(2026, 12, 1, 9, tzinfo=UTC)
EVERY = {"mode": "every", "cooldown_days": 0, "expiry_days": 7}


def _facts(**over: object) -> SendFacts:
    base: dict[str, object] = {
        "record": {"type": "incident", "priority": "p3"},
        "requester_is_person": True,
        "counter_after": 1,
        "requester_count_after": 1,
        "last_invite_at": None,
    }
    return SendFacts(**{**base, **over})  # type: ignore[arg-type]  # test values by name


def test_every_closure_sends() -> None:
    assert decide(EVERY, _facts(), NOW).send


def test_nobody_to_ask_sends_nothing() -> None:
    assert decide(EVERY, _facts(requester_is_person=False), NOW).skip == "not_a_person"


def test_a_condition_on_the_record() -> None:
    rules = {**EVERY, "condition": {"field": "priority", "op": "in", "value": ["p1", "p2"]}}
    assert decide(rules, _facts(), NOW).skip == "condition_false"
    assert decide(rules, _facts(record={"priority": "p1"}), NOW).send


def test_every_nth_and_every_nth_of_a_requester() -> None:
    nth = {**EVERY, "mode": "nth", "n": 3}
    assert [decide(nth, _facts(counter_after=c), NOW).send for c in (1, 2, 3, 6)] == [
        False,
        False,
        True,
        True,
    ]
    mine = {**EVERY, "mode": "nth_requester", "n": 2}
    assert not decide(mine, _facts(requester_count_after=1), NOW).send
    assert decide(mine, _facts(requester_count_after=2), NOW).send


def test_cooldown_per_requester() -> None:
    rules = {**EVERY, "cooldown_days": 30}
    recent = _facts(last_invite_at=NOW - timedelta(days=10))
    assert decide(rules, recent, NOW).skip == "cooldown"
    assert decide(rules, _facts(last_invite_at=NOW - timedelta(days=31)), NOW).send


def test_d191_the_link_lasts_at_most_14_days() -> None:
    assert expires_at(NOW, 7) == NOW + timedelta(days=7)
    assert expires_at(NOW, 60) == NOW + timedelta(days=LINK_DAYS_MAX)


def test_tokens_are_stored_only_as_their_hash() -> None:
    token, stored = new_token()
    assert stored == token_hash(token)
    assert token not in stored
    assert len(stored) == 64


VERSION = {
    "scale": [{"code": c} for c in ("poor", "ok", "great")],
    "questions": [
        {"key": "overall", "kind": "rating", "label": {"en": "How did we do?"}},
        {
            "key": "why",
            "kind": "single",
            "options": [{"code": "slow"}, {"code": "rude"}],
            "show_when": {"field": "answers.overall", "op": "eq", "value": "poor"},
            "required": True,
        },
        {"key": "more", "kind": "text"},
        {"key": "again", "kind": "yes_no"},
    ],
}


def test_answers_follow_the_invites_own_version() -> None:
    assert answer_problems(VERSION, {"overall": "great"}) == []
    assert answer_problems(VERSION, {}) == [("answers.overall", "required")]
    assert answer_problems(VERSION, {"overall": "poor"}) == [("answers.why", "required")]
    assert answer_problems(VERSION, {"overall": "great", "why": "slow"}) == [
        ("answers.why", "not_shown")
    ]
    assert answer_problems(VERSION, {"overall": "superb", "ghost": 1}) == [
        ("answers.ghost", "unknown_question"),
        ("answers.overall", "invalid_choice"),
    ]
    assert answer_problems(VERSION, {"overall": "ok", "more": "x" * 2001}) == [
        ("answers.more", "value_too_long")
    ]


def test_normalised_free_text_apart() -> None:
    stored = normalise(
        VERSION, {"overall": "poor", "why": "slow", "more": " late ", "again": False}
    )
    assert stored.level == "poor"
    assert list(stored.coded) == [("overall", "poor"), ("why", "slow"), ("again", "no")]
    assert stored.free_text == {"more": "late"}
