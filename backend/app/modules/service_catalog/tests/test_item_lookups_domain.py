"""Lookup questions (WP-047b S2c; REQ-CAT-009): their shape, without I/O."""

import uuid

from app.modules.service_catalog.domain.items import (
    AssetScope,
    Question,
    QuestionKind,
    answer_problems,
    lookup_ids,
    question_problems,
)

ONE = str(uuid.uuid4())
TWO = str(uuid.uuid4())
ASSET = Question("laptop", {"en": "Laptop"}, QuestionKind.ASSET, scope=AssetScope.MINE)
CIS = Question("cis", {"en": "Systems"}, QuestionKind.CI, multiple=True)


def test_valid_lookup_questions() -> None:
    assert question_problems([ASSET, CIS]) == []


def test_scope_and_multiple_belong_to_lookups_only() -> None:
    no_scope = Question("a", {"en": "A"}, QuestionKind.ASSET)
    scoped_site = Question("s", {"en": "S"}, QuestionKind.SITE, scope=AssetScope.MINE)
    many_text = Question("t", {"en": "T"}, QuestionKind.TEXT, multiple=True)
    assert question_problems([no_scope, scoped_site, many_text]) == [
        ("questions.0.scope", "required"),
        ("questions.1.scope", "not_allowed"),
        ("questions.2.multiple", "not_allowed"),
    ]


def test_answer_shapes() -> None:
    assert answer_problems([ASSET], {"laptop": ONE}) == []
    assert answer_problems([ASSET], {"laptop": [ONE]}) == [("answers.laptop", "invalid_value")]
    assert answer_problems([CIS], {"cis": [ONE, TWO]}) == []
    assert answer_problems([CIS], {"cis": [ONE, ONE]}) == [("answers.cis", "invalid_value")]
    eleven = [str(uuid.uuid4()) for _ in range(11)]
    assert answer_problems([CIS], {"cis": eleven}) == [("answers.cis", "too_many_values")]


def test_lookup_ids() -> None:
    assert lookup_ids(CIS, [ONE, "nope"]) == [uuid.UUID(ONE)]
    assert lookup_ids(ASSET, ONE) == [uuid.UUID(ONE)]
    text = Question("t", {"en": "T"}, QuestionKind.TEXT)
    assert lookup_ids(text, ONE) == []
