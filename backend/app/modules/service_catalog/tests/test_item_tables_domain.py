"""Repeating rows on an item form (WP-047b S2b; REQ-CAT-010): domain, no I/O."""

from app.modules.service_catalog.domain.items import (
    TOO_MANY_ROWS,
    Column,
    Question,
    QuestionKind,
    answer_problems,
    form_rule_problems,
    question_problems,
)

PEOPLE = Question(
    "people",
    {"en": "People and their access"},
    QuestionKind.TABLE,
    required=True,
    columns=(
        Column("name", {"en": "Name"}, QuestionKind.TEXT, required=True),
        Column(
            "level",
            {"en": "Access"},
            QuestionKind.CHOICE,
            options=("read", "write"),
        ),
        Column("until", {"en": "Until"}, QuestionKind.DATE),
    ),
    max_rows=2,
)


def test_a_valid_table_question() -> None:
    assert question_problems([PEOPLE]) == []


def test_ac1_up_to_the_maximum_rows_and_one_more_is_refused() -> None:
    two = [{"name": "Sara", "level": "read"}, {"name": "Ali", "level": "write"}]
    assert answer_problems([PEOPLE], {"people": two}) == []
    three = [*two, {"name": "Omar"}]
    assert answer_problems([PEOPLE], {"people": three}) == [("answers.people", TOO_MANY_ROWS)]


def test_each_cell_is_checked_by_its_column() -> None:
    rows = [
        {"name": "", "level": "admin", "until": "tomorrow"},
        {"name": "Ali", "ghost": "x"},
    ]
    assert answer_problems([PEOPLE], {"people": rows}) == [
        ("answers.people.0.name", "required"),
        ("answers.people.0.level", "invalid_choice"),
        ("answers.people.0.until", "invalid_date"),
        ("answers.people.1.ghost", "unknown_question"),
    ]


def test_a_required_table_needs_a_row_and_rows_are_objects() -> None:
    assert answer_problems([PEOPLE], {}) == [("answers.people", "required")]
    assert answer_problems([PEOPLE], {"people": []}) == [("answers.people", "required")]
    assert answer_problems([PEOPLE], {"people": ["Sara"]}) == [("answers.people", "invalid_value")]


def test_table_definition_problems() -> None:
    bad = Question(
        "t",
        {"en": "T"},
        QuestionKind.TABLE,
        columns=(
            Column("a", {"en": "A"}, QuestionKind.ATTACHMENT),
            Column("a", {"en": "A again"}),
            Column("c", {"en": "C"}, QuestionKind.CHOICE),
        ),
        max_rows=51,
    )
    assert question_problems([bad]) == [
        ("questions.0.max_rows", "out_of_range"),
        ("questions.0.columns.0.kind", "invalid_choice"),
        ("questions.0.columns.1.key", "duplicate"),
        ("questions.0.columns.2.options", "required"),
    ]
    empty = Question("t", {"en": "T"}, QuestionKind.TABLE)
    assert question_problems([empty]) == [
        ("questions.0.max_rows", "required"),
        ("questions.0.columns", "required"),
    ]


def test_only_a_table_has_columns_or_rows() -> None:
    text = Question(
        "t", {"en": "T"}, QuestionKind.TEXT, columns=(Column("a", {"en": "A"}),), max_rows=3
    )
    assert question_problems([text]) == [
        ("questions.0.columns", "not_allowed"),
        ("questions.0.max_rows", "not_allowed"),
    ]


def test_a_rule_never_sets_a_table() -> None:
    rule = {
        "id": "x",
        "when": {"field": "people", "op": "is_null"},
        "then": [{"do": "set", "field": "people", "value": "Sara"}],
    }
    assert form_rule_problems([rule], [PEOPLE], []) == [
        ("form_rules.0.then.0.do", "invalid_choice")
    ]
