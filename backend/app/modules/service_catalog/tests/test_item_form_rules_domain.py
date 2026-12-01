"""Item form sections and rules (WP-047b S2a; REQ-CAT-011): domain, no I/O."""

import json
from pathlib import Path
from typing import Any

import pytest

from app.modules.service_catalog.domain.items import (
    NOT_SHOWN,
    Question,
    QuestionAudience,
    QuestionKind,
    Section,
    answer_problems,
    form_rule_problems,
    ruled_form,
    section_problems,
)

VECTORS = json.loads(
    (Path(__file__).parents[5] / "docs/architecture/item-form-vectors.json").read_text("utf-8")
)


def _q(key: str, *, section: str | None = None, required: bool = False) -> Question:
    return Question(
        key,
        {"en": key},
        QuestionKind.CHOICE if key == "device" else QuestionKind.TEXT,
        required,
        ("laptop", "desktop", "phone") if key == "device" else (),
        section=section,
    )


def _section(key: str) -> Section:
    return Section(key, {"en": key.title()})


@pytest.mark.parametrize("case", VECTORS["cases"], ids=lambda c: c["name"])
def test_vectors(case: dict[str, Any]) -> None:
    """AC2: the server gives the shared vectors' exact results (the browser runs the same)."""
    questions = [
        Question(
            q["key"],
            {"en": q["key"]},
            QuestionKind.TEXT,
            bool(q.get("required")),
            section=q.get("section"),
        )
        for q in case["questions"]
    ]
    form = ruled_form(
        questions,
        case["answers"],
        sections=[_section(s) for s in case["sections"]],
        form_rules=case["rules"],
        quantity=case["quantity"],
    )
    expect = case["expect"]
    assert sorted(form.shown) == expect["shown"]
    assert sorted(form.required) == expect["required"]
    assert sorted(form.keep) == expect["keep"]
    assert dict(form.set_answers) == expect["set_answers"]


LAPTOP_RULE = {
    "id": "not_laptop",
    "when": {"field": "device", "op": "ne", "value": "laptop"},
    "then": [{"do": "hide", "field": "section.laptop"}],
}
QUESTIONS = [_q("device", required=True), _q("ram", section="laptop", required=True)]
SECTIONS = [_section("laptop")]


def test_hidden_section_answer_is_refused() -> None:
    """AC1: an answer to a question in a hidden section is refused, labelled."""
    found = answer_problems(
        QUESTIONS,
        {"device": "desktop", "ram": "16"},
        sections=SECTIONS,
        form_rules=[LAPTOP_RULE],
    )
    assert found == [("answers.ram", NOT_SHOWN)]


def test_hidden_section_questions_are_not_required() -> None:
    assert (
        answer_problems(
            QUESTIONS, {"device": "desktop"}, sections=SECTIONS, form_rules=[LAPTOP_RULE]
        )
        == []
    )


def test_shown_section_questions_are_required() -> None:
    assert answer_problems(
        QUESTIONS, {"device": "laptop"}, sections=SECTIONS, form_rules=[LAPTOP_RULE]
    ) == [("answers.ram", "required")]


def test_kept_answer_is_not_refused() -> None:
    rule = {
        "id": "quiet",
        "when": {"field": "device", "op": "eq", "value": "phone"},
        "then": [{"do": "hide", "field": "note", "keep_value": True}],
    }
    found = answer_problems(
        [_q("device"), _q("note")], {"device": "phone", "note": "x"}, form_rules=[rule]
    )
    assert found == []


def test_rule_set_value_satisfies_required() -> None:
    rule = {
        "id": "hq",
        "when": {"field": "device", "op": "eq", "value": "laptop"},
        "then": [{"do": "set", "field": "floor", "value": "3"}],
    }
    found = answer_problems(
        [_q("device"), _q("floor", required=True)], {"device": "laptop"}, form_rules=[rule]
    )
    assert found == []


def test_technician_question_unknown_to_requester_even_with_rules() -> None:
    staff = Question(
        "cost_code",
        {"en": "Cost code"},
        QuestionKind.TEXT,
        shown_to=frozenset({QuestionAudience.TECHNICIAN}),
    )
    found = answer_problems([_q("device"), staff], {"cost_code": "x"}, form_rules=[])
    assert found == [("answers.cost_code", "unknown_question")]


def test_no_rules_no_change() -> None:
    """An item saved before S2 keeps its form: no sections, no rules, the same answers check."""
    assert answer_problems(QUESTIONS, {"device": "laptop", "ram": "8"}) == []
    assert answer_problems(QUESTIONS, {"device": "laptop"}) == [("answers.ram", "required")]


def test_section_problems() -> None:
    sections = [_section("laptop"), _section("laptop"), Section("Bad", {})]
    questions = [_q("device", section="missing")]
    assert section_problems(sections, questions) == [
        ("form_sections.1.key", "duplicate"),
        ("form_sections.2.key", "invalid_key"),
        ("form_sections.2.label.en", "required"),
        ("questions.0.section", "unknown_section"),
    ]


def test_too_many_sections() -> None:
    sections = [_section(f"s{i}") for i in range(11)]
    assert ("form_sections", "too_many_values") in section_problems(sections, [])


def test_form_rule_problems() -> None:
    rules = [
        {
            "id": "a",
            "when": {"field": "quantity", "op": "gt", "value": 2},
            "then": [
                {"do": "set", "field": "quantity", "value": 1},
                {"do": "require", "field": "section.laptop"},
                {"do": "hide", "field": "section.laptop", "keep_value": True},
                {"do": "hide", "field": "nowhere"},
            ],
        }
    ]
    found = form_rule_problems(rules, QUESTIONS, SECTIONS)
    assert found == [
        ("form_rules.0.then.3.field", "not_a_form_field"),
        ("form_rules.0.then.0.field", "not_a_form_field"),
        ("form_rules.0.then.1.do", "invalid_choice"),
        ("form_rules.0.then.2.keep_value", "invalid_value"),
    ]


def test_valid_rules_have_no_problems() -> None:
    assert form_rule_problems([LAPTOP_RULE], QUESTIONS, SECTIONS) == []


def test_quantity_question_key_clashes_with_rules() -> None:
    questions = [_q("quantity")]
    assert ("questions.0.key", "duplicate") in form_rule_problems(
        [
            LAPTOP_RULE
            | {
                "when": {"field": "quantity", "op": "gt", "value": 1},
                "then": [{"do": "require", "field": "quantity"}],
            }
        ],
        questions,
        [],
    )
