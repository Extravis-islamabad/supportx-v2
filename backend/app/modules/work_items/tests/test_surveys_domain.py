"""Survey definitions' rules (survey engine SV1; ADM-069 to ADM-073), pure."""

from typing import Any

from app.modules.work_items.domain.surveys import problems, render, text_in


def _draft(**changes: Any) -> dict[str, Any]:  # noqa: ANN401 - test overrides
    base: dict[str, Any] = {
        "names": {"en": "After closure", "ar": "بعد الإغلاق"},
        "record_types": ["incident"],
        "scale": [
            {"code": "poor", "label": {"en": "Poor"}},
            {"code": "ok", "label": {"en": "OK"}},
            {"code": "great", "label": {"en": "Great", "ar": "ممتاز"}},
        ],
        "questions": [
            {
                "key": "overall",
                "kind": "rating",
                "label": {"en": "How did we do?"},
                "required": True,
            },
            {
                "key": "why",
                "kind": "text",
                "label": {"en": "What went wrong?"},
                "show_when": {"field": "answers.overall", "op": "eq", "value": "poor"},
            },
        ],
        "rules": {"mode": "every", "cooldown_days": 30, "expiry_days": 14},
        "messages": {"thanks": {"en": "Thank you"}},
        "low_rating_level": "poor",
    }
    base.update(changes)
    return base


def codes(found: list[tuple[str, str]]) -> set[tuple[str, str]]:
    return set(found)


def test_a_well_formed_draft_has_no_problems() -> None:
    assert problems(_draft()) == []


def test_english_is_required_and_only_known_languages() -> None:
    found = codes(problems(_draft(names={"ar": "اسم", "fr": "Nom"})))
    assert ("names.en", "required") in found
    assert ("names.fr", "invalid_choice") in found


def test_scale_codes_are_stable_slugs_unique_and_two_to_ten() -> None:
    found = codes(problems(_draft(scale=[{"code": "Bad Code", "label": {"en": "x"}}])))
    assert ("scale", "invalid_count") in found
    assert ("scale[0].code", "invalid_code") in found
    dup = [{"code": "a", "label": {"en": "A"}}, {"code": "a", "label": {"en": "B"}}]
    assert ("scale[1].code", "duplicate") in codes(
        problems(_draft(scale=dup, low_rating_level=None))
    )


def test_exactly_one_rating_question_and_unique_keys() -> None:
    two = [
        {"key": "a", "kind": "rating", "label": {"en": "A"}},
        {"key": "a", "kind": "rating", "label": {"en": "B"}},
    ]
    found = codes(problems(_draft(questions=two)))
    assert ("questions", "one_rating_required") in found
    assert ("questions[1].key", "duplicate") in found


def test_options_only_on_choice_questions_and_show_when_reads_earlier_answers_only() -> None:
    qs = [
        {
            "key": "pick",
            "kind": "single",
            "label": {"en": "Pick"},
            "options": [{"code": "x", "label": {"en": "X"}}],
        },
        {
            "key": "overall",
            "kind": "rating",
            "label": {"en": "R"},
            "options": [{"code": "y", "label": {"en": "Y"}}, {"code": "z", "label": {"en": "Z"}}],
        },
        {
            "key": "later",
            "kind": "text",
            "label": {"en": "L"},
            "show_when": {"field": "answers.never", "op": "eq", "value": "x"},
        },
    ]
    found = codes(problems(_draft(questions=qs)))
    assert ("questions[0].options", "invalid_count") in found  # a choice needs two
    assert ("questions[1].options", "not_allowed") in found
    assert any(f.startswith("questions[2].show_when") for f, _ in found)


def test_sending_rules_and_the_low_level() -> None:
    bad = {"mode": "nth", "n": 0, "cooldown_days": -1, "expiry_days": 0}
    found = codes(problems(_draft(rules=bad, low_rating_level="awful")))
    assert {
        ("rules.n", "out_of_range"),
        ("rules.cooldown_days", "out_of_range"),
        ("rules.expiry_days", "out_of_range"),
        ("low_rating_level", "invalid_choice"),
    } <= found
    cond = {
        "mode": "every",
        "cooldown_days": 0,
        "expiry_days": 7,
        "condition": {"field": "requester_salary", "op": "eq", "value": 1},
    }
    assert any(f.startswith("rules.condition") for f, _ in problems(_draft(rules=cond)))


def test_render_falls_back_to_english_and_shows_only_answer_conditions() -> None:
    sent_when = {"field": "priority", "op": "eq", "value": "high"}
    shown = render(_draft(rules={"mode": "every", "condition": sent_when}), "ur")
    assert shown["name"] == "After closure"  # no Urdu: English
    assert [lvl["label"] for lvl in shown["scale"]] == ["Poor", "OK", "Great"]
    assert render(_draft(), "ar")["scale"][2]["label"] == "ممتاز"
    assert shown["questions"][1]["conditional"] is True
    # A question's condition reads earlier answers' codes only: the answering page needs it.
    assert shown["questions"][1]["show_when"] == _draft()["questions"][1]["show_when"]
    assert shown["questions"][0]["show_when"] is None
    # The sending rule reads the record's facts: never shown to whoever answers.
    assert "rules" not in shown
    assert "priority" not in str(shown)
    assert text_in(None, "ar") == ""


def test_a_closed_link_uses_the_surveys_own_words_in_the_readers_language() -> None:
    """ADM-072 AC1-AC2: the reader's language, else English, else nothing (the generic label)."""
    from app.modules.work_items.domain.surveys import closed_message, render  # noqa: PLC0415

    definition = {
        "messages": {
            "expired": {"en": "This survey has closed.", "ar": "انتهى هذا الاستبيان."},
            "answered": {"en": "Thanks, we already have your answer."},
            "thanks": {"en": "Thank you!", "ur": "شکریہ!"},
        }
    }
    assert closed_message(definition, "expired", "ar") == {"message": "انتهى هذا الاستبيان."}
    assert closed_message(definition, "answered", "ar") == {
        "message": "Thanks, we already have your answer."
    }  # no Arabic: English
    assert closed_message({"messages": {}}, "expired", "en") == {}  # none: the generic label
    assert closed_message({}, "answered", "ur") == {}
    assert render(definition, "ur")["thanks"] == "شکریہ!"
    assert render({}, "en")["thanks"] == ""
