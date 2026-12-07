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

from sqlalchemy import ColumnElement, FromClause, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import False_
from sqlalchemy.sql.util import ClauseAdapter

from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.labels import plain_label
from app.shared.reporting import (
    Cardinality,
    Dimension,
    DimensionKind,
    Relation,
    ReportingSource,
    ReportProjection,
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


_DATES = frozenset({FieldType.DATETIME, FieldType.DATE})


async def _rows_of(
    session: AsyncSession,
    subject: Any,  # noqa: ANN401 - identity_access.Subject, as the port
    projection: ReportProjection,
    alias: FromClause,
) -> ColumnElement[bool]:
    """The owner's `visible_rows` for `subject`, over `alias` instead of the view."""
    rows: ColumnElement[bool] = ClauseAdapter(alias).traverse(
        await projection.visible_rows(session, subject)
    )
    return rows


async def _add_many(
    session: AsyncSession,
    subject: Any,  # noqa: ANN401 - identity_access.Subject, as the port
    source: ReportingSource,
    relation: Relation,
    into: _Widened,
) -> None:
    """One MANY relation as figures per record (S6b, REQ-RPT-025 AC2).

    How many, and the latest and earliest of each date the viewer may see ("tasks.count",
    "tasks.done_at.latest").

    Each is a correlated subquery over the child's own view, keyed to the record's ID, counting
    only the child rows the owner's `visible_rows` lets this viewer see, and with `points_at`
    only those whose CI or asset that owner lets them see too (lane A's condition): a hidden
    child is never counted (lane B's B6). Nothing is joined, so a record is never multiplied.
    """
    try:
        projection = projection_for(relation.projection)
        target = projection_for(relation.points_at[0]) if relation.points_at else None
    except UnknownProjectionError:
        return  # a child, or what it points at, nobody can vouch for: not offered at all
    if not isinstance(relation.foreign_key, str):
        return  # a MANY relation names the child's column holding the record's ID
    figures = [f"{relation.name}.count"] + [
        f"{relation.name}.{name}.{which}"
        for name, spec in projection.fields.items()
        if not spec.internal and spec.type in _DATES
        for which in AGGREGATES
    ]
    child = projection.view.alias(f"rel_{relation.name}")
    child_rows = await _rows_of(session, subject, projection, child)
    rows: FromClause = child
    target_rows: ColumnElement[bool] | None = None
    if target is not None and relation.points_at is not None:
        pointed = target.view.alias(f"rel_{relation.name}_target")
        target_rows = await _rows_of(session, subject, target, pointed)
        rows = child.join(
            pointed, and_(pointed.c[target.key] == child.c[relation.points_at[1]], target_rows)
        )
    if isinstance(child_rows, False_) or isinstance(target_rows, False_):
        # The viewer may read none of them (no CMDB or assets right): "0 linked CIs" would be
        # false for them, so the figures are withheld, never 0 (the coordinator, #810): not
        # offered, and a saved or shared report using one is refused as not permitted.
        into.withheld.update(figures)
        return
    conditions = [child.c[relation.foreign_key] == source.fields.id_column, child_rows]
    visible = offered(projection, await projection.visible_fields(session, subject))

    def per_record(value: ColumnElement[Any]) -> ColumnElement[Any]:
        return select(value).select_from(rows).where(*conditions).scalar_subquery()

    count = f"{relation.name}.count"
    into.fields[count] = FilterField(
        per_record(func.count()), FieldType.INTEGER, sortable=True, simple=False
    )
    into.dimensions[count] = Dimension(DimensionKind.NUMBER)
    for name, spec in projection.fields.items():
        if spec.internal or spec.type not in _DATES:
            continue  # only dates have a latest and an earliest; never a person or a code
        for which, aggregate in (("latest", func.max), ("earliest", func.min)):
            full = f"{relation.name}.{name}.{which}"
            if name not in visible:
                into.withheld.add(full)
                continue
            into.fields[full] = FilterField(
                per_record(aggregate(child.c[spec.column])), spec.type, sortable=True, simple=False
            )
            into.dimensions[full] = Dimension(DimensionKind.DATETIME)


async def widen(session: AsyncSession, subject: Any, source: ReportingSource) -> ReportingSource:  # noqa: ANN401 - identity_access.Subject, as the port
    """The source with its relations' fields, as `subject` may see them."""
    into = _Widened(dict(source.fields.fields), dict(source.dimensions), set(source.withheld))
    for relation in source.relations:
        if relation.cardinality is Cardinality.ONE:
            await _add(session, subject, source, relation, into)
        else:
            await _add_many(session, subject, source, relation, into)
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


AGGREGATES = ("latest", "earliest")


def related_labels(source: ReportingSource, name: str) -> tuple[str, str | None, str | None] | None:
    """A related field's label keys and figure; None for the record's own fields.

    ("relation.requester", "report_field.name", None) for a related field; ("relation.tasks",
    None, "count") for how many; ("relation.tasks", "report_field.task_done_at", "latest") for
    the latest of a date. The builder groups each under its relation.
    """
    relation_name = relation_of(name)
    relation = next((r for r in source.relations if r.name == relation_name), None)
    if relation is None:  # the record's own field, or no such relation
        return None
    rest = name.split(".", 1)[1]
    if relation.cardinality is Cardinality.MANY and rest == "count":
        return (relation.label, None, "count")
    field_name, _, figure = rest.partition(".")
    if figure and figure not in AGGREGATES:
        return None
    try:
        spec = projection_for(relation.projection).fields.get(field_name)
    except UnknownProjectionError:
        return None
    if spec is None:
        return None
    return (relation.label, spec.label, figure or None)


def related_names(source: ReportingSource, language: str) -> dict[str, str]:
    """Every related field's name as the console shows it, for files and emails."""
    names: dict[str, str] = {}
    for name in source.fields.fields:
        labels = related_labels(source, name)
        if labels is None:
            continue
        relation, field, figure = labels
        words = {"relation": plain_label(relation, language)}
        if field is not None:
            words["field"] = plain_label(field, language)
        key = f"reports.related_{figure}" if figure else "reports.related_field"
        names[name] = plain_label(key, language, **words)
    return names
