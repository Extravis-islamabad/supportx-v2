"""Worklogs as a report source (REQ-RPT-017; 0237; plan reviewed by lanes A and B, 12-08).

The incident world of test_reports_api.py. Worklogs are written by SQL with exact owners, weeks,
minutes and costs (the worklog API's own rules are test_parts_api.py's).
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from tests.db import test_reports_api
from tests.db.test_incidents_api import CONSOLE, Org, World
from tests.db.test_people_measures import _grant

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports

ENTITY = "incident_worklog"
NOW = datetime.now(UTC)
THIS_WEEK = NOW - timedelta(days=1)
LAST_WEEK = NOW - timedelta(days=8)


async def _log(
    world: World,
    org: Org,
    item: dict[str, Any],
    owner: uuid.UUID,
    started: datetime,
    minutes: int,
    *,
    billable: bool = False,
    cost: Decimal | None = None,
    draft: bool = False,
) -> uuid.UUID:
    worklog_id = uuid.uuid4()
    await world.sql(
        "INSERT INTO work_item_worklogs (id, tenant_id, work_item_id, owner_id, worklog_type,"
        " started_at, ended_at, minutes, billable, cost_rate, technician_cost, draft)"
        " VALUES ($1, $2, $3, $4, 'fix', $5, $6, $7, $8, $9, $10, $11)",
        worklog_id,
        org.tenant,
        uuid.UUID(item["id"]),
        owner,
        started,
        started + timedelta(minutes=minutes),
        minutes,
        billable,
        None if cost is None else Decimal("60.00"),
        cost,
        draft,
    )
    return worklog_id


async def _run(world: World, org: Org, user: uuid.UUID, **definition: Any) -> Any:  # noqa: ANN401 - JSON
    return await world.call(
        "POST",
        "/reports/run",
        org,
        user,
        json={"definition": {"entity": ENTITY, **definition}},
        headers=CONSOLE,
    )


def _cells(body: dict[str, Any]) -> dict[tuple[Any, ...], list[Any]]:
    return {tuple(row["keys"]): row["values"] for row in body["rows"]}


async def test_req_rpt_017_ac2_hours_per_technician_per_week(reports: World) -> None:
    world = reports
    a = world.a
    item = await world.create(a, a.admin, group_id=str(a.ga))
    await _log(world, a, item, a.tech_a, THIS_WEEK, 90)
    await _log(world, a, item, a.tech_a, LAST_WEEK, 30)
    await _log(world, a, item, a.tech_b, THIS_WEEK, 60, billable=True)
    await _log(world, a, item, a.tech_b, THIS_WEEK, 600, draft=True)  # a draft never counts
    removed = await _log(world, a, item, a.tech_b, THIS_WEEK, 600)
    await world.sql(
        "UPDATE work_item_worklogs SET deleted_at = now() WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        removed,
    )
    response = await _run(
        world,
        a,
        a.admin,
        group_by=[{"field": "owner_id"}],
        measures=["hours", "billable_hours", "count"],
    )
    assert response.status_code == 200, response.text
    cells = _cells(response.json())
    assert [float(v) for v in cells[(str(a.tech_a),)][:2]] == [2.0, 0.0]
    assert [float(v) for v in cells[(str(a.tech_b),)][:2]] == [1.0, 1.0]
    weekly = await _run(
        world,
        a,
        a.admin,
        group_by=[{"field": "owner_id"}, {"field": "started_at", "bucket": "week"}],
        measures=["hours"],
    )
    assert weekly.status_code == 200, weekly.text
    tech_a_weeks = sorted(
        float(row["values"][0]) for row in weekly.json()["rows"] if row["keys"][0] == str(a.tech_a)
    )
    assert tech_a_weeks == [0.5, 1.5]  # two weeks, kept apart


async def test_a_worklog_counts_only_on_a_record_the_viewer_may_see_and_in_its_tenant(
    reports: World,
) -> None:
    world = reports
    a, b = world.a, world.b
    mine = await world.create(a, a.admin, group_id=str(a.ga))
    other = await world.create(a, a.admin, group_id=str(a.gb))
    theirs = await world.create(b, b.admin)
    await _log(world, a, mine, a.tech_a, THIS_WEEK, 60)
    await _log(world, a, other, a.tech_b, THIS_WEEK, 120)
    await _log(world, b, theirs, b.tech_a, THIS_WEEK, 600)
    seen_by_admin = await _run(world, a, a.admin, measures=["hours"])
    assert float(seen_by_admin.json()["totals"][0]) == 3.0  # tenant B's never
    # A technician sees their group's records only (by group: no person field, open).
    by_group = await _run(world, a, a.tech_a, group_by=[{"field": "group_id"}], measures=["hours"])
    assert by_group.status_code == 200, by_group.text
    assert set(_cells(by_group.json())) == {(str(a.ga),)}


async def test_d204_per_person_hours_need_the_people_right_or_are_ones_own(
    reports: World,
) -> None:
    """Lane B (D-204): logged hours per named person are effort figures, protected as a whole."""
    world = reports
    a = world.a
    item = await world.create(a, a.admin, group_id=str(a.ga))
    await _log(world, a, item, a.tech_a, THIS_WEEK, 60)
    by_person = {"group_by": [{"field": "owner_id"}], "measures": ["hours"]}
    refused = await _run(world, a, a.tech_a, **by_person)
    assert (refused.status_code, refused.json()["code"]) == (403, "people_measures_not_permitted")
    own = await _run(
        world,
        a,
        a.tech_a,
        **by_person,
        filter={"field": "owner_id", "op": "eq", "value": str(a.tech_a)},
    )
    assert own.status_code == 200, own.text


async def test_d184_technician_cost_needs_view_costs_wherever_it_is_named(
    reports: World,
) -> None:
    """Lane B: a measure, a filter or a grouping on the technician cost, each refused alike."""
    world = reports
    a = world.a
    item = await world.create(a, a.admin, group_id=str(a.ga))
    await _log(world, a, item, a.tech_a, THIS_WEEK, 60, cost=Decimal("60.00"))
    await _grant(world, a, a.tech_a, [("reports.view_people_measures", "all")])
    for definition in (
        {"measures": ["technician_cost"]},
        {"measures": ["hours"], "filter": {"field": "technician_cost", "op": "gt", "value": 0}},
        {"measures": ["hours"], "group_by": [{"field": "technician_cost"}]},
    ):
        refused = await _run(world, a, a.tech_a, **definition)
        assert (refused.status_code, refused.json()["code"]) == (403, "field_not_permitted"), (
            definition
        )
    allowed = await _run(world, a, a.admin, measures=["technician_cost"])
    assert allowed.status_code == 200, allowed.text
    assert Decimal(str(allowed.json()["totals"][0])) == Decimal("60.00")


async def test_cost_by_technician_needs_both_view_costs_and_the_people_right(
    reports: World,
) -> None:
    """Lane B: cost per person divided by hours gives a pay rate, so it takes both rights."""
    world = reports
    a = world.a
    item = await world.create(a, a.admin, group_id=str(a.ga))
    await _log(world, a, item, a.tech_b, THIS_WEEK, 60, cost=Decimal("60.00"))
    cost_by_person = {"group_by": [{"field": "owner_id"}], "measures": ["technician_cost"]}
    await _grant(world, a, a.tech_a, [("incidents.view_costs", "all")])  # costs, not people
    only_costs = await _run(world, a, a.tech_a, **cost_by_person)
    assert (only_costs.status_code, only_costs.json()["code"]) == (
        403,
        "people_measures_not_permitted",
    )
    await _grant(world, a, a.lead, [("reports.view_people_measures", "all")])  # people only
    only_people = await _run(world, a, a.lead, **cost_by_person)
    assert (only_people.status_code, only_people.json()["code"]) == (
        403,
        "field_not_permitted",  # the people right alone never opens the technician cost
    )
    both = await _run(world, a, a.admin, **cost_by_person)
    assert both.status_code == 200, both.text


async def test_d204_the_people_right_at_group_counts_only_their_groups_records(
    reports: World,
) -> None:
    """Lane B: OWN_GROUPS narrowing on the joined record's group, as for incidents."""
    world = reports
    a = world.a
    theirs = await world.create(a, a.admin, group_id=str(a.ga))
    others = await world.create(a, a.admin, group_id=str(a.gb))
    await _log(world, a, theirs, a.tech_b, THIS_WEEK, 60)
    await _log(world, a, others, a.tech_b, THIS_WEEK, 240)
    await _grant(world, a, a.tech_a, [("reports.view_people_measures", "group")])
    narrowed = await _run(world, a, a.tech_a, group_by=[{"field": "owner_id"}], measures=["hours"])
    assert narrowed.status_code == 200, narrowed.text
    assert [float(v) for v in _cells(narrowed.json())[(str(a.tech_b),)]] == [1.0]  # ga only
