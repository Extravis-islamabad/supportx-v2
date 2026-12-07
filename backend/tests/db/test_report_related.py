"""Reports S6a through the real incident source and projections (ADR-056, REQ-RPT-025 AC1).

An incident report by its requester's name or its group's fields: the LEFT JOIN on the owner's
view never multiplies incidents (lane B's B1), and a related row the viewer may not see reads as
no related row at all. It groups into the same "None" bucket, a filter for its value finds
nothing, `is_null` finds it with the truly empty ones, and the base row still counts (the
coordinator's conditions 1 and 2, lane B's B5). Its cell lists exactly its records (B3).
"""

import csv
import io
import uuid
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import ColumnElement, FromClause

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import PermissionDenied
from app.core.tenancy import TenantContext
from app.modules.analytics.api.routes import STORAGE_STATE
from app.modules.analytics.domain.definition import ReportDefinition
from app.modules.analytics.service.compiler import compile_report
from app.modules.analytics.service.related import relation_of
from app.modules.analytics.service.runner import resolve_provider
from app.shared.reporting import (
    ProjectionField,
    ReportProjection,
    projection_for,
    register_projection,
    unregister_projection,
)
from tests.db import test_cmdb_api as cmdb_test
from tests.db import test_report_exports as exports_test
from tests.db import test_reports_api
from tests.db import test_resource_access as access_test
from tests.db import test_survey_reports as surveys
from tests.db import test_work_item_cis_api as cis_test
from tests.db.test_incidents_api import CONSOLE, World
from tooling.db_testing import ThrowawayDatabase

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports
ran = test_reports_api.ran
run = test_reports_api.run


async def _seed(world: World) -> None:
    """Org A: two incidents in GA, one in GB, one with no group; org B's never counts."""
    a = world.a
    await world.create(a, a.admin, group_id=str(a.ga))
    await world.create(a, a.admin, group_id=str(a.ga), requester_id=str(a.requester2))
    await world.create(a, a.admin, group_id=str(a.gb), requester_id=str(a.requester2))
    await world.create(a, a.admin)
    await world.create(world.b, world.b.admin, group_id=str(world.b.ga))


async def _group_name(world: World, group: uuid.UUID) -> str:
    rows = await world.sql("SELECT name FROM support_groups WHERE id = $1", group)
    return str(rows[0]["name"])


class _Hiding:
    """The real group projection, with one group the viewer may not see (a narrowed scope)."""

    def __init__(self, inner: ReportProjection, hidden: uuid.UUID) -> None:
        self.inner = inner
        self.hidden = hidden
        self.name = inner.name
        self.key = inner.key

    @property
    def view(self) -> FromClause:
        return self.inner.view

    @property
    def fields(self) -> Mapping[str, ProjectionField]:
        return self.inner.fields

    async def visible_fields(self, session: Any, subject: Any) -> frozenset[str]:  # noqa: ANN401 - the port
        return await self.inner.visible_fields(session, subject)

    async def visible_rows(self, session: Any, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401 - the port
        del session, subject
        return self.view.c.id != self.hidden


@pytest.fixture
async def hiding_ga(reports: World) -> AsyncIterator[World]:
    real = projection_for("organization.group")
    unregister_projection(real.name)
    register_projection(_Hiding(real, reports.a.ga))
    yield reports
    unregister_projection(real.name)
    register_projection(real)


async def test_a_related_grouping_never_multiplies_incidents(reports: World) -> None:
    world, a = reports, reports.a
    await _seed(world)
    plain = await ran(world, a, a.admin)
    by_name = await ran(world, a, a.admin, group_by=[{"field": "requester.name"}])
    by_group = await ran(world, a, a.admin, group_by=[{"field": "group.id"}])
    assert plain["totals"] == by_name["totals"] == by_group["totals"] == [4]
    assert sum(r["values"][0] for r in by_name["rows"]) == 4
    assert sum(r["values"][0] for r in by_group["rows"]) == 4
    counts = {r["keys"][0]: r["values"][0] for r in by_group["rows"]}
    assert counts == {str(a.ga): 2, str(a.gb): 1, None: 1}
    # The requester's name is shown as it is (TEXT), never as an unknown code.
    assert all(isinstance(r["keys"][0], str) for r in by_name["rows"])


async def test_a_hidden_related_row_reads_as_none_and_its_value_is_never_found(
    hiding_ga: World,
) -> None:
    world, a = hiding_ga, hiding_ga.a
    await _seed(world)
    by_group = await ran(world, a, a.admin, group_by=[{"field": "group.id"}])
    counts = {r["keys"][0]: r["values"][0] for r in by_group["rows"]}
    # GA's two incidents still count, in the one "None" bucket with the truly ungrouped one.
    assert counts == {str(a.gb): 1, None: 3}
    assert by_group["totals"] == [4]
    ga = await _group_name(world, a.ga)
    found = await ran(world, a, a.admin, filter={"field": "group.name", "op": "eq", "value": ga})
    assert found["totals"] == [0]  # filtering for the hidden value finds nothing
    empty = await ran(world, a, a.admin, filter={"field": "group.name", "op": "is_null"})
    assert empty["totals"] == [3]  # hidden and empty alike: is_null tells them apart never
    gb = await _group_name(world, a.gb)
    seen = await ran(world, a, a.admin, filter={"field": "group.name", "op": "eq", "value": gb})
    assert seen["totals"] == [1]


async def test_a_related_cell_lists_exactly_its_records(hiding_ga: World) -> None:
    world, a = hiding_ga, hiding_ga.a
    await _seed(world)
    definition = {"entity": "incident", "group_by": [{"field": "group.id"}]}
    result = await ran(world, a, a.admin, group_by=definition["group_by"])
    assert all(r["drill"] is None for r in result["rows"])  # no list filter: by cell (B3)
    assert result["drill_by_cell"] is True  # the screens read this (lane A's #803 review)
    for cell, expected in (([None], 3), ([str(a.gb)], 1), ([str(a.ga)], 0)):
        response = await world.call(
            "POST",
            "/reports/records",
            a,
            a.admin,
            json={"definition": definition, "language": "en", "cell": cell},
            headers=CONSOLE,
        )
        assert response.status_code == 200, response.text
        assert response.json()["total"] == expected, cell


async def test_refused_one_hop_and_the_builder_lists_what_is_offered(reports: World) -> None:
    world, a = reports, reports.a
    for deeper in ("department.site.name", "requester.department.site_id", "group.nothing"):
        response = await run(world, a, a.admin, group_by=[{"field": deeper}])
        assert response.status_code == 422, (deeper, response.text)
    listed = await world.call("GET", "/reports/entities/incident", a, a.admin, headers=CONSOLE)
    assert listed.status_code == 200, listed.text
    fields = {f["name"]: f for f in listed.json()["fields"]}
    assert fields["requester.name"]["relation_label"] == "relation.requester"
    assert fields["requester.name"]["field_label"] == "report_field.name"
    assert fields["requester.name"]["dimension"]["kind"] == "text"
    assert fields["department.site_id"]["dimension"]["reference"] == "site"
    assert fields["priority"]["relation_label"] is None


async def test_d180_masked_names_are_refused_as_not_permitted(reports: World) -> None:
    """B2: under a support grant that masks names, `requester.name` is the owner's no.

    Every path (run, records, export, schedule, widget) takes its source from the same
    `_WithPeople.source`, so the refusal is the compile's: shown here on the real incident
    source and person projection, with the request's context marked as masking names.
    """
    world, a = reports, reports.a
    policy = world.app.state.policy
    masked = TenantContext(a.tenant, a.admin, mask_names=True)
    async with policy.database.tenant_session(TenantContext(a.tenant)) as session:
        subject = await policy.compile(session, a.tenant, a.admin)
    async with policy.database.tenant_session(masked) as session:
        session.info[SESSION_TENANT_KEY] = masked
        source = await resolve_provider("incident", subject).source(session, subject)
    assert "requester.name" in source.withheld
    assert "requester.name" not in source.fields.fields
    definition = ReportDefinition.model_validate(
        {"entity": "incident", "group_by": [{"field": "requester.name"}]}
    )
    with pytest.raises(PermissionDenied) as refused:
        compile_report(definition, source, now=datetime.now(UTC), zone="UTC")
    assert refused.value.instance_code == "field_not_permitted"


async def test_a_survey_source_offers_no_related_fields_and_refuses_one(reports: World) -> None:
    """Lane B's pin (#803, with D-210): survey sources declare no relations, so no related field
    reaches anonymous results; a definition naming one is refused as unknown before any query.
    """
    world, a = reports, reports.a
    policy = world.app.state.policy
    async with policy.database.tenant_session(TenantContext(a.tenant)) as session:
        subject = await policy.compile(session, a.tenant, a.admin)
        for entity in ("survey_invite", "survey_response", "survey_answer"):
            source = await resolve_provider(entity, subject).source(session, subject)
            assert source.relations == (), entity
            assert not source.joins, entity
            assert not any(relation_of(name) for name in source.fields.fields), entity
    # Lane B's re-check: an otherwise valid definition (one survey pinned, as D-210 asks), so
    # the only thing refused is the related name, and the reason says so.
    viewer = await surveys._viewer(world, a, "all")  # noqa: SLF001 - the survey tests' helpers
    survey = await surveys._anonymous(world, a, ["portal"] * 6)  # noqa: SLF001
    pinned = {"field": "survey", "op": "eq", "value": str(survey)}

    async def grouped_by(field: str) -> Any:  # noqa: ANN401 - the response
        return await world.call(
            "POST",
            "/reports/run",
            a,
            viewer,
            json={
                "definition": {
                    "entity": "survey_response",
                    "filter": pinned,
                    "group_by": [{"field": field}],
                }
            },
            headers=CONSOLE,
        )

    control = await grouped_by("channel")
    assert control.status_code == 200, control.text  # the same definition, a field it has
    for field in (
        "requester.name",
        "technician.name",
        "group.id",
        "tasks.count",
        "tasks.created_at.latest",
    ):
        refused = await grouped_by(field)
        assert refused.status_code == 422, (field, refused.text)
        error = refused.json()["errors"][0]
        assert (error["field"], error["code"]) == ("group_by[0].field", "unknown_dimension"), field


# --- S6b: one-to-many relations as figures per record (REQ-RPT-025 AC2) ----------------------


async def _with_tasks(world: World, count: int, **fields: Any) -> uuid.UUID:  # noqa: ANN401 - JSON
    a = world.a
    item = await world.create(a, a.admin, group_id=str(a.ga), **fields)
    for n in range(count):
        made = await world.call(
            "POST",
            f"/incidents/{item['id']}/tasks",
            a,
            a.admin,
            json={"title": f"Step {n + 1}"},
            headers=CONSOLE,
        )
        assert made.status_code == 201, made.text
    return uuid.UUID(item["id"])


class _HidingDone:
    """The real task projection, with done tasks hidden from the viewer (a narrowed scope)."""

    def __init__(self, inner: ReportProjection) -> None:
        self.inner = inner
        self.name = inner.name
        self.key = inner.key

    @property
    def view(self) -> FromClause:
        return self.inner.view

    @property
    def fields(self) -> Mapping[str, ProjectionField]:
        return self.inner.fields

    async def visible_fields(self, session: Any, subject: Any) -> frozenset[str]:  # noqa: ANN401 - the port
        return await self.inner.visible_fields(session, subject)

    async def visible_rows(self, session: Any, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401 - the port
        del session, subject
        return self.view.c.status != "done"


async def test_tasks_per_incident_never_multiply_and_count_only_visible_tasks(
    reports: World,
) -> None:
    world, a = reports, reports.a
    two = await _with_tasks(world, 2)
    await _with_tasks(world, 0)
    by_count = await ran(world, a, a.admin, group_by=[{"field": "tasks.count"}])
    assert {r["keys"][0]: r["values"][0] for r in by_count["rows"]} == {2: 1, 0: 1}
    assert by_count["totals"] == [2]  # two incidents, however many tasks
    some = await ran(world, a, a.admin, filter={"field": "tasks.count", "op": "gt", "value": 0})
    assert some["totals"] == [1]
    # Lane B's B6: a task the viewer may not see is never counted.
    await world.sql(
        "UPDATE work_item_tasks SET status = 'done' WHERE id = ("
        " SELECT id FROM work_item_tasks WHERE work_item_id = $1 ORDER BY id LIMIT 1)",
        two,
    )
    real = projection_for("work_items.task")
    unregister_projection(real.name)
    register_projection(_HidingDone(real))
    try:
        hidden = await ran(world, a, a.admin, group_by=[{"field": "tasks.count"}])
    finally:
        unregister_projection(real.name)
        register_projection(real)
    assert {r["keys"][0]: r["values"][0] for r in hidden["rows"]} == {1: 1, 0: 1}


async def test_figures_per_record_reach_the_records_view_and_its_headers(reports: World) -> None:
    """The coordinator's condition 3: the records path names and fills them like the run."""
    world, a = reports, reports.a
    await _with_tasks(world, 3, subject="Three steps")
    response = await world.call(
        "POST",
        "/reports/records",
        a,
        a.admin,
        json={
            "definition": {
                "entity": "incident",
                "columns": ["subject", "tasks.count", "tasks.created_at.latest"],
            },
            "language": "en",
        },
        headers=CONSOLE,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["headers"] == ["Subject", "Tasks (count)", "Tasks: Created (latest)"]
    row = next(r for r in body["records"] if r["cells"][0] == "Three steps")
    assert row["cells"][1] == "3"
    assert row["cells"][2]  # a date, named


async def test_figures_per_record_and_related_names_reach_an_export(
    reports: World, migrated_db: ThrowawayDatabase
) -> None:
    """The coordinator's condition 3: the export path heads and fills them like the screen."""
    world, a = reports, reports.a
    storage = exports_test.MemoryStorage()
    setattr(world.app.state, STORAGE_STATE, storage)
    try:
        await _with_tasks(world, 2, subject="Two steps")
        requested = await exports_test._request(  # noqa: SLF001 - the export tests' own helpers
            world,
            a,
            a.admin,
            format="csv",
            content="records",
            definition={"entity": "incident", "columns": ["subject", "tasks.count", "group.id"]},
        )
        assert requested.status_code == 202, requested.text
        await exports_test._build(migrated_db, storage, a, requested.json()["id"])  # noqa: SLF001
        data = (
            await world.call("GET", f"/reports/exports/{requested.json()['id']}/file", a, a.admin)
        ).content
    finally:
        setattr(world.app.state, STORAGE_STATE, None)
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    at = next(i for i, r in enumerate(rows) if r[:1] == ["Subject"])
    assert rows[at] == ["Subject", "Tasks (count)", "Group: Group"]
    two = next(r for r in rows[at + 1 :] if r[0] == "Two steps")
    assert two[1] == "2"


# --- #810 lane B: points_at on the REAL CMDB projection --------------------------------------


async def _records_cis(world: World, user: uuid.UUID, subject: str) -> Any:  # noqa: ANN401 - JSON
    a = world.a
    response = await world.call(
        "POST",
        "/reports/records",
        a,
        user,
        json={
            "definition": {"entity": "incident", "columns": ["subject", "cis.count"]},
            "language": "en",
        },
        headers=CONSOLE,
    )
    assert response.status_code == 200, response.text
    return next(r["cells"][1] for r in response.json()["records"] if r["cells"][0] == subject)


async def test_a_ci_the_real_cmdb_scope_hides_is_never_counted(reports: World) -> None:
    """Lane B's #810 block: an incident linked to two CIs, one hidden by an ADR-053 rule."""
    world, a = reports, reports.a
    await access_test._edition(world, a, "enterprise")  # noqa: SLF001 - its own helpers
    states = await cmdb_test._states(world, a)  # noqa: SLF001
    live, other = (s["id"] for s in list(states.values())[:2])
    tag = uuid.uuid4().hex[:6]
    shown = (await access_test._made(world, a, f"Shown {tag}", "server"))["id"]  # noqa: SLF001
    hidden = (await access_test._made(world, a, f"Hidden {tag}", "server"))["id"]  # noqa: SLF001
    for ci, state in ((shown, live), (hidden, other)):
        await world.sql(
            "UPDATE cmdb_cis SET state_id = $3 WHERE tenant_id = $1 AND id = $2",
            a.tenant, uuid.UUID(ci), uuid.UUID(state),
        )  # fmt: skip
    subject = f"Two CIs {tag}"
    item = await world.create(a, a.admin, subject=subject)
    linked = await cis_test._link(world, a, a.admin, f"/incidents/{item['id']}", [shown, hidden])  # noqa: SLF001
    assert linked.status_code in (200, 201), linked.text
    assert await _records_cis(world, a.admin, subject) == "2"
    grants = [("incidents.view", "all"), ("reports.view", "all"), ("cmdb.view", "all")]
    async with access_test._holding(world, a, a.requester, grants) as narrowed:  # noqa: SLF001
        made = await access_test._rule(world, a, narrowed, "ci", {"state_ids": [live]})  # noqa: SLF001
        assert made.status_code == 201, made.text
        await access_test._edition(world, a, "enterprise")  # noqa: SLF001 - drop cached subjects
        assert await _records_cis(world, a.requester, subject) == "1"
    await access_test._edition(world, a, "enterprise")  # noqa: SLF001


async def test_a_viewer_who_reads_no_cis_is_never_told_zero(reports: World) -> None:
    """The coordinator on #810: withheld, not 0. Not offered, and refused on a saved report."""
    world, a = reports, reports.a
    grants = [("incidents.view", "all"), ("reports.view", "all")]  # no cmdb.view at all
    async with access_test._holding(world, a, a.requester, grants):  # noqa: SLF001
        await access_test._edition(world, a, "enterprise")  # noqa: SLF001 - drop cached subjects
        listed = await world.call("GET", "/reports/entities/incident", a, a.requester)
        assert listed.status_code == 200, listed.text
        names = {f["name"] for f in listed.json()["fields"]}
        assert "cis.count" not in names
        assert "tasks.count" in names  # tasks are the record's own: still there
        refused = await world.call(
            "POST",
            "/reports/run",
            a,
            a.requester,
            json={"definition": {"entity": "incident", "group_by": [{"field": "cis.count"}]}},
            headers=CONSOLE,
        )
        assert refused.status_code == 403, refused.text
        assert refused.json()["code"] == "field_not_permitted"
    await access_test._edition(world, a, "enterprise")  # noqa: SLF001
