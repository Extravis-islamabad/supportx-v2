"""A person field compares as the text it is stored as, the UUID bound as that text (AST-004).

Before the fix the DSL's `uuid.UUID` was bound as a uuid against `custom ->> 'key'` (text):
PostgreSQL has no `text = uuid` operator, and every person filter was a 500.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy.dialects import postgresql

from app.modules.metadata.domain.fields import FieldType
from app.modules.metadata.infra.expressions import PersonText, value_expression, value_sql
from app.shared.api.filters import FieldType as FilterType
from app.shared.api.filters import FilterField, ResourceFields, compile_filter

PERSON = uuid.UUID("0190c3a4-7b1e-7c2d-9a4f-3e5d6c7b8a91")
# The driver the app runs on: it renders a cast per bound type, so a uuid would show as `::UUID`.
DIALECT = postgresql.asyncpg.dialect()  # type: ignore[no-untyped-call]  # SQLAlchemy's dialect is untyped


def _compiled(op: str, value: object) -> tuple[str, list[object]]:
    """The SQL as asyncpg gets it and each bound value as the driver gets it (lists flattened)."""
    column = value_expression("work_items", "duty_manager", FieldType.PERSON)
    fields = ResourceFields(
        "work_items",
        {"custom.duty_manager": FilterField(column, FilterType.UUID)},
        column,  # any column: these tests never sort or page
    )
    where = compile_filter(
        {"field": "custom.duty_manager", "op": op, "value": value}, fields, now=datetime.now(UTC)
    )
    compiled = where.compile(dialect=DIALECT)
    bound: list[object] = []
    for bind, name in compiled.bind_names.items():
        assert isinstance(bind.type, PersonText), bind.type  # never bound as a uuid
        process = bind.type.bind_processor(DIALECT)
        raw = compiled.params[name]
        bound.extend(
            process(item) if process is not None else item
            for item in (raw if isinstance(raw, list) else [raw])
        )
    return str(compiled), bound


def test_eq_binds_the_canonical_text_and_never_casts_to_uuid() -> None:
    sql, bound = _compiled("eq", str(PERSON).upper())
    assert bound == [str(PERSON)]
    assert "::UUID" not in sql.upper()
    assert value_sql("work_items", "duty_manager", FieldType.PERSON)[0] in sql  # the index's text


def test_in_binds_each_person_as_text() -> None:
    other = uuid.UUID("0190c3a4-7b1e-7c2d-9a4f-3e5d6c7b8a92")
    sql, bound = _compiled("in", [str(PERSON), str(other).upper()])
    assert "::UUID" not in sql.upper()
    assert bound == [str(PERSON), str(other)]


def test_person_text_canonicalises_a_uuid_or_its_text() -> None:
    person = PersonText()
    assert person.process_bind_param(str(PERSON).upper(), DIALECT) == str(PERSON)
    assert person.process_bind_param(PERSON, DIALECT) == str(PERSON)
    assert person.process_bind_param(None, DIALECT) is None
