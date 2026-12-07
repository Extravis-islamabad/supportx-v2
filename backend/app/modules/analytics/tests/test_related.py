"""Reports S6a: related records' fields (ADR-056), compiled without a database.

A stand-in projection of people ("test.person"): a name (a person, TEXT), a team the viewer may
not see, an internal scope column, and rows limited to `visible`. The test source relates its
`technician_id` to it as "technician".
"""

import uuid
from collections.abc import Iterator, Mapping
from dataclasses import replace
from typing import Any

import pytest
from sqlalchemy import Boolean, ColumnElement, FromClause, Uuid, column, table
from sqlalchemy.dialects import postgresql

from app.core.errors import PermissionDenied, ValidationFailed
from app.modules.analytics.service.compiler import compile_report, drill_filter, records_of
from app.modules.analytics.service.related import related_labels, widen, with_joins
from app.modules.analytics.tests.test_domain import NOW, _definition, _source
from app.shared.api.filters import FieldType
from app.shared.reporting import (
    Cardinality,
    Dimension,
    DimensionKind,
    PeopleAccess,
    ProjectionField,
    Relation,
    register_projection,
    unregister_projection,
)

VIEW = table(
    "rpt_test_person",
    column("id", Uuid()),
    column("name"),
    column("team"),
    column("visible", Boolean()),
)


class _People:
    name = "test.person"
    view: FromClause = VIEW
    key = "id"
    fields: Mapping[str, ProjectionField] = {
        "name": ProjectionField(
            "name",
            FieldType.STRING,
            "report_field.name",
            Dimension(DimensionKind.TEXT, person=True),
        ),
        "team": ProjectionField("team", FieldType.STRING, "report_field.team"),
        "visible": ProjectionField("visible", FieldType.BOOLEAN, "x", internal=True),
    }

    async def visible_fields(self, session: Any, subject: Any) -> frozenset[str]:  # noqa: ANN401 - the port's shape
        del session, subject
        return frozenset({"name"})  # "team" is the owner's to keep from this viewer

    async def visible_rows(self, session: Any, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401 - the port's shape
        del session, subject
        return VIEW.c.visible.is_(True)


PEOPLE = _People()
RELATION = Relation("technician", "test.person", Cardinality.ONE, "technician_id", "relation.x")


@pytest.fixture(autouse=True)
def _registered() -> Iterator[None]:
    register_projection(PEOPLE)
    yield
    unregister_projection(PEOPLE.name)


async def _widened(**changes: Any) -> Any:  # noqa: ANN401 - a ReportingSource
    base = replace(_source(), relations=(RELATION,), **changes)
    session: Any = None  # the stand-in projection reads no session
    return await widen(session, None, base)


def _sql(statement: Any) -> str:  # noqa: ANN401 - a SQLAlchemy statement
    return str(statement.compile(dialect=postgresql.dialect()))  # type: ignore[no-untyped-call]  # SQLAlchemy factory


async def test_offered_fields_withheld_ones_and_never_the_internal_one() -> None:
    source = await _widened()
    assert "technician.name" in source.fields.fields
    assert source.dimensions["technician.name"].kind == DimensionKind.TEXT
    assert "technician.team" in source.withheld  # the owner's no: refused as not permitted
    assert "technician.team" not in source.fields.fields
    assert "technician.visible" not in source.withheld  # internal: never named at all
    assert "technician.visible" not in source.fields.fields
    assert source.persons == {"technician.name"}  # every field of a person counts as one
    assert related_labels(source, "technician.name") == ("relation.x", "report_field.name")
    assert related_labels(source, "priority") is None


async def test_a_withheld_link_withholds_everything_it_links_to() -> None:
    source = await _widened(withheld=frozenset({"technician_id"}))
    assert {"technician.name", "technician.team"} <= source.withheld
    assert "technician" not in source.joins
    with pytest.raises(PermissionDenied):
        compile_report(
            _definition(group_by=[{"field": "technician.name"}]), source, now=NOW, zone="UTC"
        )


async def test_refused_not_permitted_or_unknown_one_hop_only() -> None:
    source = await _widened()
    team = _definition(filter={"field": "technician.team", "op": "eq", "value": "x"})
    with pytest.raises(PermissionDenied):
        compile_report(team, source, now=NOW, zone="UTC")
    for unknown in ("technician.visible", "technician.name.length", "technician.group.name"):
        with pytest.raises(ValidationFailed):
            compile_report(_definition(group_by=[{"field": unknown}]), source, now=NOW, zone="UTC")


async def test_joined_only_when_named_left_and_on_the_owners_rows() -> None:
    source = await _widened()
    plain = compile_report(
        _definition(group_by=[{"field": "priority"}]), source, now=NOW, zone="UTC"
    )
    assert "rel_technician" not in _sql(plain.grouped)  # nothing named, nothing joined
    by_name = compile_report(
        _definition(group_by=[{"field": "technician.name"}]), source, now=NOW, zone="UTC"
    )
    sql = _sql(by_name.grouped)
    # LEFT: a technician the viewer may not see leaves the incident counted, its name NULL; the
    # owner's rows go into ON (never WHERE), rebound to the join's alias.
    assert "LEFT OUTER JOIN rpt_test_person AS rel_technician ON" in sql
    on = sql.split(" ON ", 1)[1].split("WHERE", 1)[0]
    assert "items.technician_id = rel_technician.id" in on
    assert "rel_technician.visible IS true" in on
    assert "rpt_test_person.visible" not in sql
    assert "rel_technician" in _sql(records_of(by_name))  # the records and cells read the same rows


async def test_a_filter_on_a_related_field_reads_the_join() -> None:
    source = await _widened()
    found = compile_report(
        _definition(filter={"field": "technician.name", "op": "is_null"}),
        source,
        now=NOW,
        zone="UTC",
    )
    sql = _sql(found.totals)
    assert "LEFT OUTER JOIN rpt_test_person AS rel_technician" in sql
    assert "rel_technician.name IS NULL" in sql  # hidden and truly empty alike (B5)


async def test_a_related_grouping_drills_by_cell_never_by_list_filter() -> None:
    source = await _widened()
    compiled = compile_report(
        _definition(group_by=[{"field": "technician.name"}]), source, now=NOW, zone="UTC"
    )
    definition = _definition(group_by=[{"field": "technician.name"}])
    assert drill_filter(definition, compiled.groups, ["Sam"], bucket_bounds={}) is None


async def test_a_related_person_is_per_person_without_the_right() -> None:
    nobody = PeopleAccess(viewer_id=uuid.uuid4(), scope=None)
    source = await _widened(people=nobody)
    # A figure about how someone performed (REQ-DSH-040), per related person: grouped or filtered.
    scorecard = {"measures": ["reopened_count"]}
    for definition in (
        _definition(group_by=[{"field": "technician.name"}], **scorecard),
        _definition(filter={"field": "technician.name", "op": "eq", "value": "Sam"}, **scorecard),
    ):
        with pytest.raises(PermissionDenied):
            compile_report(definition, source, now=NOW, zone="UTC")
    everyone = await _widened(people=PeopleAccess(viewer_id=uuid.uuid4(), scope="all"))
    allowed = _definition(group_by=[{"field": "technician.name"}], **scorecard)
    compile_report(allowed, everyone, now=NOW, zone="UTC")


async def test_an_unregistered_projection_offers_nothing() -> None:
    unregister_projection(PEOPLE.name)
    source = await _widened()
    assert not any(name.startswith("technician.") for name in source.fields.fields)
    assert not source.joins


def test_with_joins_leaves_a_source_without_relations_as_it_is() -> None:
    source = _source()
    assert with_joins(source, ["priority", "technician.name"]) is source


# Lane B's S6 guard: TEXT shows a value as it is, so only people's and things' own words may use
# it, never a code. Every TEXT dimension registered today, by projection and field.
TEXT_ALLOWED = {("identity_access.person", "name")}


def test_text_dimensions_are_only_names() -> None:
    import app.main  # noqa: F401, PLC0415 - every module's projections, registered at import
    from app.shared.reporting import projection_for, registered_projections  # noqa: PLC0415

    assert "identity_access.person" in registered_projections()
    found = {
        (name, field)
        for name in registered_projections()
        if name != PEOPLE.name
        for field, spec in projection_for(name).fields.items()
        if spec.dimension is not None and spec.dimension.kind == DimensionKind.TEXT
    }
    assert found <= TEXT_ALLOWED


async def test_the_result_says_a_related_grouping_drills_by_cell() -> None:
    """Lane A's #803 review: the screens decide from the server, never their own list of kinds."""
    from app.modules.analytics.service.compiler import drills_by_cell  # noqa: PLC0415

    source = await _widened()
    related = compile_report(
        _definition(group_by=[{"field": "technician.name"}]), source, now=NOW, zone="UTC"
    )
    hours = compile_report(
        _definition(group_by=[{"field": "created_at", "bucket": "hour_of_day"}]),
        source,
        now=NOW,
        zone="UTC",
    )
    own = compile_report(_definition(group_by=[{"field": "priority"}]), source, now=NOW, zone="UTC")
    assert drills_by_cell(related.groups)
    assert drills_by_cell(hours.groups)
    assert not drills_by_cell(own.groups)
