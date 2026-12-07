"""Related records' fields in a report (ADR-056 §3-§4, REQ-RPT-025 AC1; reports S6a).

A source names its relations (an incident's requester, group, site...), each to a projection the
related entity's owner registered. `widen` adds, for the subject, every field the owner offers
them as `<relation>.<field>` ("requester.name", "department.site_id"), one hop only (ADR-056 §7):
anything deeper is simply not a field, so it is refused as unknown. What the owner withholds from
this subject (`visible_fields`, ADR-047, D-180 masking) is named in `withheld`, so a saved,
scheduled or exported definition using it is refused as not permitted, never shown blank; an
internal scope column is never named at all.

Rows: the owner's `visible_rows` goes into the LEFT JOIN's ON clause, rebound to the join's alias.
A related row the viewer may not see then reads exactly like no related row (NULL): it groups
into the same "None" bucket, a filter on its fields never matches it, `is_null` matches it with
the truly empty ones, and the base row still counts (the coordinator's conditions 1 and 2, lane
B's B5). A ONE projection's key is unique, so the join never multiplies base rows (lane B's B1).

`with_joins` joins only the relations a definition names (the coordinator's Q1), on every path
that compiles one: runs, records, cells, exports, schedules and widgets.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from typing import Any

from sqlalchemy import ColumnElement, FromClause, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.util import ClauseAdapter

from app.shared.api.filters import FilterField, ResourceFields
from app.shared.reporting import (
    Cardinality,
    Dimension,
    Relation,
    ReportingSource,
    UnknownProjectionError,
    offered,
    projection_for,
)


def relation_of(name: str) -> str | None:
    """The relation a field name reaches through ("requester" for "requester.name"), or None."""
    if "." not in name or name.startswith("custom."):
        return None
    return name.split(".", 1)[0]


_WITHHELD = object()  # the record's own link is hidden from this viewer


def _foreign_key(source: ReportingSource, relation: Relation) -> Any:  # noqa: ANN401 - a SQLAlchemy column, None or _WITHHELD
    """The source's column holding the related key; None when it has none, or `_WITHHELD`."""
    key_field = relation.foreign_key
    if not isinstance(key_field, str):
        return key_field
    if key_field in source.withheld:
        return _WITHHELD  # ADR-047 hides the link from this viewer: so is what it links to
    found = source.fields.get(key_field)
    return found.column if found is not None else None


@dataclass
class _Widened:
    """What `widen` adds, relation by relation."""

    fields: dict[str, FilterField]
    dimensions: dict[str, Dimension]
    withheld: set[str]
    joins: dict[str, tuple[FromClause, ColumnElement[bool]]] = dataclass_field(default_factory=dict)
    persons: set[str] = dataclass_field(default_factory=set)


async def _add(
    session: AsyncSession,
    subject: Any,  # noqa: ANN401 - identity_access.Subject, as the port
    source: ReportingSource,
    relation: Relation,
    into: _Widened,
) -> None:
    """One ONE relation's fields, as `subject` may see them."""
    try:
        projection = projection_for(relation.projection)
    except UnknownProjectionError:
        return  # its owner has not registered it (yet): offered nowhere
    named = {
        name: f"{relation.name}.{name}"
        for name, spec in projection.fields.items()
        if not spec.internal
    }
    foreign_key = _foreign_key(source, relation)
    if foreign_key is _WITHHELD:
        into.withheld.update(named.values())
        return
    if foreign_key is None:
        return
    visible = offered(projection, await projection.visible_fields(session, subject))
    alias = projection.view.alias(f"rel_{relation.name}")
    rows = ClauseAdapter(alias).traverse(await projection.visible_rows(session, subject))
    into.joins[relation.name] = (alias, and_(alias.c[projection.key] == foreign_key, rows))
    about_a_person = any(
        spec.dimension is not None and spec.dimension.is_person
        for spec in projection.fields.values()
    )
    for name, full in named.items():
        spec = visible.get(name)
        if spec is None:
            into.withheld.add(full)  # the owner keeps it from this viewer (B2: masked names too)
            continue
        into.fields[full] = FilterField(
            alias.c[spec.column], spec.type, sortable=True, simple=False
        )
        if spec.dimension is not None:
            into.dimensions[full] = spec.dimension
        if about_a_person:
            into.persons.add(full)


async def widen(session: AsyncSession, subject: Any, source: ReportingSource) -> ReportingSource:  # noqa: ANN401 - identity_access.Subject, as the port
    """The source with its ONE relations' fields, as `subject` may see them."""
    into = _Widened(dict(source.fields.fields), dict(source.dimensions), set(source.withheld))
    for relation in source.relations:
        if relation.cardinality is Cardinality.ONE:  # MANY: measures per record (S6b)
            await _add(session, subject, source, relation, into)
    return replace(
        source,
        fields=ResourceFields(
            source.fields.name, into.fields, source.fields.id_column, source.fields.default_sort
        ),
        dimensions=into.dimensions,
        withheld=frozenset(into.withheld),
        joins=into.joins,
        persons=frozenset(into.persons),
    )


def with_joins(source: ReportingSource, names: Iterable[str]) -> ReportingSource:
    """The source with the relations `names` reach joined in (LEFT, on the owner's rows only)."""
    used = sorted({r for r in map(relation_of, names) if r is not None and r in source.joins})
    if not used:
        return source
    rows = source.rows
    for relation in used:
        alias, on = source.joins[relation]
        rows = rows.outerjoin(alias, on)
    return replace(source, rows=rows, joins={})


def related_labels(source: ReportingSource, name: str) -> tuple[str, str] | None:
    """A related field's label keys: its relation's and its own; None for the record's own.

    ("relation.requester", "report_field.name"): the builder groups it under its relation.
    """
    relation_name = relation_of(name)
    if relation_name is None:
        return None
    relation = next((r for r in source.relations if r.name == relation_name), None)
    if relation is None:
        return None
    try:
        spec = projection_for(relation.projection).fields.get(name.split(".", 1)[1])
    except UnknownProjectionError:
        return None
    return (relation.label, spec.label) if spec is not None else None
