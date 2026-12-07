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
from sqlalchemy import Boolean, ColumnElement, FromClause, Uuid, column, false, table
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
    assert related_labels(source, "technician.name") == ("relation.x", "report_field.name", None)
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


# S6b: a one-to-many relation as figures per record. A stand-in child ("test.link": a link row
# with a date and the CI it points at) and a stand-in CI projection that hides some CIs.
LINK_VIEW = table(
    "rpt_test_link",
    column("id", Uuid()),
    column("work_item_id", Uuid()),
    column("ci_id", Uuid()),
    column("made_at"),
    column("kind"),
    column("made_by", Uuid()),
)
CI_VIEW = table("rpt_test_ci", column("id", Uuid()), column("secret", Boolean()))


class _Links:
    name = "test.link"
    view: FromClause = LINK_VIEW
    key = "id"
    fields: Mapping[str, ProjectionField] = {
        "work_item_id": ProjectionField("work_item_id", FieldType.UUID, "x", internal=True),
        "ci_id": ProjectionField("ci_id", FieldType.UUID, "report_field.ci_id"),
        "made_at": ProjectionField("made_at", FieldType.DATETIME, "report_field.created_at"),
        "kind": ProjectionField("kind", FieldType.ENUM, "report_field.kind"),
        # A person on each child (who made the link): never a figure, latest or earliest.
        "made_by": ProjectionField(
            "made_by",
            FieldType.UUID,
            "report_field.made_by",
            Dimension(DimensionKind.REFERENCE, reference="user"),
        ),
    }

    async def visible_fields(self, session: Any, subject: Any) -> frozenset[str]:  # noqa: ANN401 - the port's shape
        del session, subject
        return frozenset({"ci_id", "made_at", "kind", "made_by"})

    async def visible_rows(self, session: Any, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401 - the port's shape
        del session, subject
        return LINK_VIEW.c.kind != "private"


class _Cis:
    name = "test.ci"
    view: FromClause = CI_VIEW
    key = "id"
    fields: Mapping[str, ProjectionField] = {}

    async def visible_fields(self, session: Any, subject: Any) -> frozenset[str]:  # noqa: ANN401 - the port's shape
        del session, subject
        return frozenset()

    async def visible_rows(self, session: Any, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401 - the port's shape
        del session, subject
        return CI_VIEW.c.secret.is_(False)


LINKS = Relation(
    "cis",
    "test.link",
    Cardinality.MANY,
    "work_item_id",
    "relation.cis",
    points_at=("test.ci", "ci_id"),
)


@pytest.fixture
def _links() -> Iterator[None]:
    register_projection(_Links())
    register_projection(_Cis())
    yield
    unregister_projection("test.link")
    unregister_projection("test.ci")


@pytest.mark.usefixtures("_links")
async def test_a_one_to_many_relation_gives_figures_per_record_counting_only_visible_rows() -> None:
    session: Any = None
    source = await widen(session, None, replace(_source(), relations=(LINKS,)))
    assert {"cis.count", "cis.made_at.latest", "cis.made_at.earliest"} <= set(source.fields.fields)
    assert "cis.kind.latest" not in source.fields.fields  # only dates have a latest
    assert "cis.ci_id.latest" not in source.fields.fields  # never a key or a person
    # The coordinator's condition 3: a person on the children gives no figure at all, so no
    # per-record figure names or counts a person (DSH-040, D-207), and none counts as one.
    assert not any(name.startswith("cis.made_by") for name in source.fields.fields)
    assert not any(name.startswith("cis.") for name in source.persons)
    assert not any(d.is_person for n, d in source.dimensions.items() if n.startswith("cis."))
    assert source.dimensions["cis.count"].kind == DimensionKind.NUMBER
    assert related_labels(source, "cis.count") == ("relation.cis", None, "count")
    assert related_labels(source, "cis.made_at.latest") == (
        "relation.cis",
        "report_field.created_at",
        "latest",
    )
    compiled = compile_report(
        _definition(group_by=[{"field": "cis.count"}]), source, now=NOW, zone="UTC"
    )
    sql = _sql(compiled.grouped)
    outer = sql.rsplit(")", 1)[1]
    assert "rpt_test_link" not in outer  # never joined to the records: no fan-out
    # Correlated on the record's key, the child's own rows only, and the CI it points at only
    # when that owner lets the viewer see it (lane A's condition, lane B's B6).
    assert "items.id = rel_cis.work_item_id" in sql
    assert "rel_cis.kind != " in sql
    assert "JOIN rpt_test_ci AS rel_cis_target ON rel_cis_target.id = rel_cis.ci_id" in sql
    assert "rel_cis_target.secret IS false" in sql


@pytest.mark.usefixtures("_links")
async def test_a_one_to_many_relation_whose_target_is_unregistered_offers_nothing() -> None:
    unregister_projection("test.ci")
    session: Any = None
    source = await widen(session, None, replace(_source(), relations=(LINKS,)))
    assert not any(name.startswith("cis.") for name in source.fields.fields)


class _NoCis(_Cis):
    """A viewer with no CMDB right at all: the owner's rows are FALSE."""

    async def visible_rows(self, session: Any, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401 - the port's shape
        del session, subject
        return false()


@pytest.mark.usefixtures("_links")
async def test_figures_the_viewer_may_not_read_at_all_are_withheld_never_zero() -> None:
    """The coordinator on #810: "0 linked CIs" would be false for someone who reads no CIs."""
    unregister_projection("test.ci")
    register_projection(_NoCis())
    session: Any = None
    source = await widen(session, None, replace(_source(), relations=(LINKS,)))
    assert not any(name.startswith("cis.") for name in source.fields.fields)  # not offered
    assert {"cis.count", "cis.made_at.latest", "cis.made_at.earliest"} <= source.withheld
    with pytest.raises(PermissionDenied) as refused:  # a saved report using one: not permitted
        compile_report(_definition(group_by=[{"field": "cis.count"}]), source, now=NOW, zone="UTC")
    assert refused.value.instance_code == "field_not_permitted"
