"""Subtotals, the 90th percentile and "others" through the real run (REQ-RPT-031)."""

import uuid

import pytest

from tests.db import test_reports_api
from tests.db.test_incidents_api import World

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports
ran = test_reports_api.ran


async def _incident(world: World, *, group: uuid.UUID | None, priority: str) -> uuid.UUID:
    a = world.a
    item = await world.create(a, a.admin, **({"group_id": str(group)} if group else {}))
    await world.sql(
        "UPDATE work_items SET priority = $2 WHERE id = $1", uuid.UUID(item["id"]), priority
    )
    return uuid.UUID(item["id"])


async def test_ac1_group_then_priority_has_a_subtotal_per_group_and_a_grand_total(
    reports: World,
) -> None:
    world, a = reports, reports.a
    for group, priority in [(a.ga, "p1"), (a.ga, "p1"), (a.ga, "p2"), (a.gb, "p3")]:
        await _incident(world, group=group, priority=priority)
    result = await ran(world, a, a.admin, group_by=[{"field": "group_id"}, {"field": "priority"}])
    subtotals = {r["keys"][0]: r["values"][0] for r in result["subtotals"]}
    assert subtotals[str(a.ga)] == 3
    assert subtotals[str(a.gb)] == 1
    assert sum(subtotals.values()) == result["totals"][0]
    # Each subtotal drills to exactly its group's records.
    ga = next(r for r in result["subtotals"] if r["keys"][0] == str(a.ga))
    assert len(await test_reports_api.listed(world, a, a.admin, ga["drill"])) == 3


async def test_ac2_the_90th_percentile_of_resolution_time_on_a_known_set(reports: World) -> None:
    world, a = reports, reports.a
    hours = list(range(1, 11))  # resolved after 1 to 10 hours, no time paused
    for hour in hours:
        item = await _incident(world, group=a.ga, priority="p3")
        await world.sql(
            "UPDATE work_items SET created_at = '2026-11-02T00:00:00+00',"
            " resolved_at = '2026-11-02T00:00:00+00'::timestamptz + make_interval(hours => $2),"
            " paused_seconds = 0 WHERE id = $1",
            item,
            hour,
        )
    result = await ran(world, a, a.admin, measures=["p90_time_to_resolve"])
    # Interpolated: the 90th of 1..10 hours is 9 + 0.1 x (10 - 9) = 9.1 hours.
    assert result["totals"] == [pytest.approx(9.1 * 3600)]


async def test_ac3_top_two_with_others_adds_up_to_the_full_total(reports: World) -> None:
    world, a = reports, reports.a
    for priority, count in [("p1", 4), ("p2", 3), ("p3", 2), ("p4", 1)]:
        for _ in range(count):
            await _incident(world, group=None, priority=priority)
    result = await ran(
        world,
        a,
        a.admin,
        group_by=[{"field": "priority"}],
        order="value_desc",
        limit=2,
    )
    assert [r["keys"][0] for r in result["rows"]] == ["p1", "p2"]
    shown = sum(r["values"][0] for r in result["rows"])
    assert result["others"] == [3]
    assert shown + result["others"][0] == result["totals"][0] == 10
