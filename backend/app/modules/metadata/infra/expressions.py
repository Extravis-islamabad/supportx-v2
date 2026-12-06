"""Typed SQL for one custom field's value inside a record's JSONB (WP-026; architecture.md §6.6).

One place for the expressions, so list filters and the indexes that speed them up (D-087) are
the very same SQL text and PostgreSQL can use the index. The key is a literal (it matches
`^[a-z][a-z0-9_]{1,39}$`, checked here again), not a bound parameter: an expression index only
serves queries whose expression is identical, constants included.

Keys are shared across tenants (two tenants may give one key different types), so every cast is
guarded by the JSON type or shape: a value of another type reads as NULL instead of failing.
"""

import re
import uuid
from typing import Any

from sqlalchemy import Boolean, Date, Dialect, Numeric, String, literal_column
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.types import TypeDecorator

from app.modules.metadata.domain.fields import FieldType

_KEY = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
_TABLE = re.compile(r"^[a-z_]{1,40}$")
NUMBERS = {FieldType.INTEGER, FieldType.DECIMAL, FieldType.CURRENCY}


def value_sql(table: str, key: str, kind: FieldType) -> tuple[str, Any]:
    """(SQL text, SQLAlchemy type) of the field's value in `table.custom`."""
    if not _KEY.fullmatch(key) or not _TABLE.fullmatch(table):
        msg = f"unsafe key or table {table!r}.{key!r}"
        raise ValueError(msg)
    raw = f"({table}.custom -> '{key}')"
    text = f"({table}.custom ->> '{key}')"
    if kind == FieldType.MULTI_CHOICE:
        return f"(CASE WHEN jsonb_typeof{raw} = 'array' THEN {raw} END)", JSONB()
    if kind in NUMBERS:
        return f"(CASE WHEN jsonb_typeof{raw} = 'number' THEN {text}::numeric END)", Numeric()
    if kind == FieldType.YES_NO:
        return f"(CASE WHEN jsonb_typeof{raw} = 'boolean' THEN {text}::boolean END)", Boolean()
    # Dates and times are built from their parts: `::date` and `::timestamptz` depend on the
    # session's DateStyle and TimeZone, so PostgreSQL refuses them in an index; make_date,
    # make_timestamp and AT TIME ZONE 'UTC' are immutable. clean_value stores exactly these shapes.

    def part(start: int, length: int) -> str:
        return f"substr({text}, {start}, {length})::int"

    if kind == FieldType.DATE:
        day = f"make_date({part(1, 4)}, {part(6, 2)}, {part(9, 2)})"
        return f"(CASE WHEN {text} ~ '^\\d{{4}}-\\d{{2}}-\\d{{2}}$' THEN {day} END)", Date()
    if kind == FieldType.DATETIME:
        seconds = f"split_part(substr({text}, 18), '+', 1)::double precision"
        moment = (
            f"(make_timestamp({part(1, 4)}, {part(6, 2)}, {part(9, 2)}, {part(12, 2)},"
            f" {part(15, 2)}, {seconds}) AT TIME ZONE 'UTC')"
        )
        shape = "'^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}(\\.\\d+)?\\+00:00$'"
        return f"(CASE WHEN {text} ~ {shape} THEN {moment} END)", TIMESTAMP(timezone=True)
    return text, String()


class PersonText(TypeDecorator[str]):
    """A person's ID as the text it is stored as (`clean_value`: lowercase canonical UUID).

    The value stays text, so a person field's filter is the same expression as its index
    (D-087); the filter DSL hands over a `uuid.UUID`, bound here as that same text. Binding it
    as a uuid compared `text = uuid`, which PostgreSQL has no operator for (lane B, AST-004).
    """

    impl = String
    cache_ok = True

    def process_bind_param(self, value: object, dialect: Dialect) -> str | None:
        """The canonical text of a UUID (or of a string that is one); None stays None."""
        del dialect
        if value is None:
            return None
        return str(value if isinstance(value, uuid.UUID) else uuid.UUID(str(value)))


def value_expression(table: str, key: str, kind: FieldType) -> Any:  # noqa: ANN401 - SQLAlchemy expression
    """The value as a typed SQLAlchemy expression (multiple choice: a JSONB array)."""
    sql, sql_type = value_sql(table, key, kind)
    return literal_column(sql, type_=PersonText() if kind == FieldType.PERSON else sql_type)


def index_name(entity: str, key: str, kind: FieldType) -> str:
    """A stable index name within PostgreSQL's 63 characters, one per key and type."""
    return f"ix_cf_{entity}_{kind.value}_{key}"[:63]


def index_sql(table: str, entity: str, key: str, kind: FieldType) -> str:
    """CREATE INDEX CONCURRENTLY for one promoted field (run by the index worker, D-088)."""
    sql, _ = value_sql(table, key, kind)
    name = index_name(entity, key, kind)
    if kind == FieldType.MULTI_CHOICE:
        return f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {table} USING gin ({sql})"
    # work_items holds every type's records, so its indexes lead with the type; a module's own
    # table (assets) holds one entity only.
    lead = "tenant_id, type" if table == "work_items" else "tenant_id"
    return f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {table} ({lead}, {sql})"
